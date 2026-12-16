"""Crash-resistant local Shadow RP persistence with validated recovery.

Only user-authored cards, scenes and dialogue are stored. API keys stay out
of the archive. Never replace a good backup with invalid primary data.
"""
from __future__ import annotations
import json
import os
from uuid import uuid4
from pathlib import Path
from rp_backup import decode_backup, encode_backup, MAX_BYTES

DEFAULT = {"characters": {"Новый персонаж": {
    "description": "", "scenario": "", "memory": "", "messages": []}}}


def _read_valid(path: Path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    return decode_backup(raw), raw


def load_data(path: Path):
    """Return (data, recovered_from_backup); never silently erase a bad file."""
    try:
        return _read_valid(path)[0], False
    except (OSError, ValueError, UnicodeError):
        pass
    try:
        return _read_valid(path.with_suffix(".bak"))[0], True
    except (OSError, ValueError, UnicodeError):
        return DEFAULT.copy() | {"characters": {
            name: card.copy() | {"messages": []}
            for name, card in DEFAULT["characters"].items()}}, False


def _atomic_write(path: Path, data: bytes):
    temp = path.with_name(path.name + ".tmp")
    try:
        with temp.open("wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def save_data(path: Path, data):
    """Validate before touching disk; retain last known-good main as backup."""
    raw = encode_backup(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        _, previous = _read_valid(path)
    except (OSError, ValueError, UnicodeError):
        previous = None
    if previous is not None:
        _atomic_write(path.with_suffix(".bak"), previous)
    _atomic_write(path, raw)


def create_import_checkpoint(path: Path, data) -> Path:
    """Preserve the complete pre-import history in a separate recoverable JSON.

    The rolling .bak is not enough: later saves can overwrite it. Validate
    before creating a checkpoint and never replace an earlier snapshot.
    """
    raw = encode_backup(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(5):
        checkpoint = path.with_name("chats-before-import-" + uuid4().hex + ".json")
        try:
            with checkpoint.open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            return checkpoint
        except FileExistsError:
            continue
        except BaseException:
            checkpoint.unlink(missing_ok=True)
            raise
    raise FileExistsError("Не удалось создать уникальную резервную копию")


# Selection is UI state, not part of local history or exported RP backups.
_LAST_CHARACTER_BASENAME = "last-character.json"
_MAX_SELECTION_BYTES = 1024


def load_last_character(chats_path: Path, characters):
    """Return a known selected name, or the same fallback as older builds."""
    try:
        with chats_path.with_name(_LAST_CHARACTER_BASENAME).open("rb") as stream:
            raw = stream.read(_MAX_SELECTION_BYTES + 1)
        if len(raw) <= _MAX_SELECTION_BYTES:
            name = json.loads(raw.decode("utf-8"))
            if isinstance(name, str) and name in characters:
                return name
    except (OSError, ValueError, RecursionError):
        pass
    return next(iter(characters), None)


def remember_last_character(chats_path: Path, name: str):
    """Best-effort preference write; never touch chats, drafts or backups."""
    if not isinstance(name, str) or not name.strip() or len(name) > 100:
        return
    try:
        path = chats_path.with_name(_LAST_CHARACTER_BASENAME)
        path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(path, json.dumps(name, ensure_ascii=False).encode("utf-8"))
    except (OSError, ValueError):
        pass


def load_drafts(chats_path: Path, characters):
    """Read local, unsent text only; it is never imported or exported with chats."""
    try:
        with chats_path.with_name("drafts.json").open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) <= MAX_BYTES:
            drafts = json.loads(raw.decode("utf-8"))
            if isinstance(drafts, dict):
                out = {}
                for name, text in drafts.items():
                    if name not in characters or not isinstance(text, str) or not text.strip():
                        continue
                    # JSON escapes can decode into lone surrogates even from
                    # valid UTF-8. One broken draft must not block its peers.
                    if any(0xD800 <= ord(char) <= 0xDFFF for char in text):
                        continue
                    out[name] = text
                return out
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def save_drafts(chats_path: Path, drafts):
    raw = json.dumps({name: text for name, text in drafts.items() if isinstance(text, str) and text.strip()},
                     ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_BYTES:
        raise ValueError("черновики занимают больше 8 МБ")
    chats_path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(chats_path.with_name("drafts.json"), raw)
