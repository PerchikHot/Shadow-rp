"""Device-local RP bookmarks. Never store dialogue text or edit a chat."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

MAX_BOOKMARKS = 100
MAX_LABEL = 80
_MAX_BYTES = 128 * 1024


@dataclass(frozen=True)
class Bookmark:
    character: str
    index: int
    anchor: str
    label: str


def _anchor(characters, name: str, index: int) -> str | None:
    entries = characters.get(name, {}).get("messages", [])
    if type(index) is not int or not 0 <= index < len(entries):
        return None
    digest = hashlib.sha256()
    # A prefix anchor tolerates future replies, but not restoring a different
    # branch that happens to contain the same text at the same line.
    for offset in range(index + 1):
        message = entries[offset]
        data = json.dumps([message["role"], message["content"]],
                          ensure_ascii=True, separators=(",", ":")).encode("ascii")
        digest.update(data + b"\n")
    return digest.hexdigest()


def create_bookmark(characters, name: str, index: int, label: str) -> Bookmark:
    label = " ".join(label.split())
    if not 1 <= len(label) <= MAX_LABEL:
        raise ValueError(f"Название должно содержать от 1 до {MAX_LABEL} символов.")
    anchor = _anchor(characters, name, index)
    if not anchor:
        raise ValueError("Этой реплики больше нет в истории.")
    return Bookmark(name, index, anchor, label)


def resolve_bookmark(characters, mark: Bookmark) -> int | None:
    return mark.index if _anchor(characters, mark.character, mark.index) == mark.anchor else None


def set_bookmark(current: list[Bookmark], mark: Bookmark) -> list[Bookmark]:
    anchored = (mark.character, mark.index, mark.anchor)
    rest = [old for old in current
            if (old.character, old.index, old.anchor) != anchored]
    if len(rest) >= MAX_BOOKMARKS:
        raise ValueError(f"Не больше {MAX_BOOKMARKS} закладок. Сначала убери ненужную.")
    return [mark, *rest]


def load_bookmarks(chats: Path) -> list[Bookmark]:
    path = chats.with_name("scene-bookmarks.json")
    try:
        with path.open("rb") as stream:
            raw = stream.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            return []
        data = json.loads(raw.decode("utf-8"))
        if (not isinstance(data, dict) or type(data.get("version")) is not int
                or data["version"] != 1 or not isinstance(data.get("bookmarks"), list)
                or len(data["bookmarks"]) > MAX_BOOKMARKS):
            return []
        result = []
        for mark in data["bookmarks"]:
            if (isinstance(mark, dict) and
                    set(mark) == {"character", "index", "anchor", "label"} and
                    isinstance(mark["character"], str) and 1 <= len(mark["character"]) <= 100 and
                    type(mark["index"]) is int and mark["index"] >= 0 and
                    isinstance(mark["anchor"], str) and re.fullmatch("[a-f0-9]{64}", mark["anchor"]) and
                    isinstance(mark["label"], str) and 1 <= len(mark["label"]) <= MAX_LABEL):
                result.append(Bookmark(**mark))
        return result
    except (OSError, ValueError, RecursionError):
        return []


def save_bookmarks(chats: Path, marks: list[Bookmark]) -> None:
    path = chats.with_name("scene-bookmarks.json")
    raw = json.dumps({"version": 1, "bookmarks": [asdict(mark) for mark in marks]},
                     ensure_ascii=False).encode("utf-8")
    if len(marks) > MAX_BOOKMARKS or len(raw) > _MAX_BYTES:
        raise ValueError("Список закладок слишком большой.")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile("wb", dir=path.parent, prefix=".scene-bookmarks-", delete=False) as stream:
            temp = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
