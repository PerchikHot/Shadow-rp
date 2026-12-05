"""Export only the user-selected local excerpt; no cards, prompts or network."""
from __future__ import annotations

from pathlib import Path

from rp_bookmarks import Bookmark, resolve_bookmark

MAX_SCENE_TURNS = 100
MAX_SCENE_BYTES = 1024 * 1024


def scene_text(characters, endpoints: list[Bookmark]) -> tuple[int, int, bytes]:
    if len(endpoints) not in (1, 2):
        raise ValueError("Выбери одну или ровно две закладки.")
    name = endpoints[0].character
    if any(mark.character != name for mark in endpoints):
        raise ValueError("Обе закладки должны быть из одной истории.")
    positions = [resolve_bookmark(characters, mark) for mark in endpoints]
    if any(index is None for index in positions):
        raise ValueError("Одна из закладок больше не соответствует истории.")
    first, last = min(positions), max(positions)
    if last - first + 1 > MAX_SCENE_TURNS:
        raise ValueError("Выбери отрывок не длиннее 100 реплик.")
    turns = characters[name]["messages"][first:last + 1]
    title = f"Shadow RP · Реплики #{first + 1}–#{last + 1}\n\n"
    result = bytearray(title.encode("utf-8"))
    for index, turn in enumerate(turns, first + 1):
        role, content = turn.get("role"), turn.get("content")
        if role not in ("assistant", "user") or not isinstance(content, str):
            raise ValueError("В отрывке есть неподдерживаемая реплика.")
        speaker = "Ты" if role == "user" else " ".join(name.split())
        section = f"#{index} · {speaker}\n\n{content}\n\n".encode("utf-8")
        if len(result) + len(section) > MAX_SCENE_BYTES:
            raise ValueError("Отрывок больше 1 МБ. Выбери меньший диапазон.")
        result.extend(section)
    return first + 1, last + 1, bytes(result)


def write_scene(destination: Path, profile: Path, content: bytes) -> None:
    target = destination.resolve()
    if target.suffix.lower() != ".txt" or target.is_relative_to(profile.resolve()):
        raise ValueError("Сохрани как .txt вне папки данных Shadow RP.")
    # Refuse to replace an existing file, even if it appeared after the dialog.
    with target.open("xb") as stream:
        stream.write(content)
