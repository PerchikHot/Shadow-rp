"""Search and safely rewind RP dialogue without altering other character cards.

Rewinding keeps the selected player message so a new reply can be generated.
The desktop UI creates a separately importable checkpoint before saving.
"""
from __future__ import annotations

from unicodedata import normalize

from rp_backup import validate_backup, encode_backup


def parse_search_query(query: str):
    # Optional speaker filters work in the existing Windows search field.
    # "role:player маяк" searches only player lines, while
    # "role:character маяк" searches only the character's responses.
    needle = query.strip().casefold()
    role_filter = None
    aliases = {
        "role:player": "user", "role:user": "user",
        "role:игрок": "user", "role:character": "assistant",
        "role:assistant": "assistant", "role:персонаж": "assistant",
    }
    parts = needle.split(maxsplit=1)
    first = parts[0] if parts else ""
    if first in aliases:
        role_filter = aliases[first]
        needle = parts[1] if len(parts) == 2 else ""
    elif first.startswith("role:"):
        raise ValueError("Неизвестный фильтр участника")
    return needle, role_filter


def search_dialogue(messages: list[dict], query: str, limit: int = 50):
    """Return recent matches as (zero-based index, role, bounded preview)."""
    if not isinstance(messages, list) or not isinstance(query, str):
        raise ValueError("Некорректный запрос поиска")
    if not 1 <= limit <= 100 or len(query) > 200:
        raise ValueError("Слишком длинный запрос поиска")
    needle, role_filter = parse_search_query(query)
    needle = normalize('NFC', needle)
    results = []
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if not isinstance(message, dict):
            continue
        role, content = message.get("role"), message.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str):
            continue
        if role_filter is not None and role != role_filter:
            continue
        # Canonical equivalence applies to the search and preview, never stored turns.
        content = normalize('NFC', content)
        folded = content.casefold()
        if needle and needle not in folded:
            continue
        # Show the matching event rather than always the first 160 chars of
        # a long scene. Preserve bounded output and never modify dialogue.
        # casefold() can expand a character (e.g. ß -> ss). Its match
        # offset is therefore not necessarily an offset into the original
        # message. Map it back before slicing a long scene for preview.
        folded_offset = folded.find(needle) if needle else 0
        match_at = 0
        if folded_offset > 0:
            offset = 0
            for position, char in enumerate(content):
                if offset + len(char.casefold()) > folded_offset:
                    match_at = position
                    break
                offset += len(char.casefold())
        start = max(0, match_at - 48)
        match_end = match_at
        if needle:
            remaining = folded_offset + len(needle) - len(content[:match_at].casefold())
            while remaining > 0 and match_end < len(content):
                remaining -= len(content[match_end].casefold())
                match_end += 1
        start = min(match_at, max(start, match_end - 160))
        end = min(len(content), start + 160)
        preview = ("…" if start else "") + " ".join(content[start:end].split())
        if end < len(content):
            preview += "…"
        results.append((index, role, preview))
        if len(results) >= limit:
            break
    return results


def rewind_to_user_turn(data: dict, character: str, turn_index: int):
    """Return a validated copy with later turns removed, never mutate input."""
    clean = validate_backup(data)
    if character not in clean["characters"]:
        raise ValueError("Персонаж не найден")
    messages = clean["characters"][character]["messages"]
    if (type(turn_index) is not int or not 0 <= turn_index < len(messages)
            or messages[turn_index]["role"] != "user"):
        raise ValueError("Выбери реплику игрока для отката")
    if turn_index == len(messages) - 1:
        raise ValueError("После этой реплики ещё нет ответа для отката")
    clean["characters"][character]["messages"] = messages[:turn_index + 1]
    encode_backup(clean)
    return clean

def branch_from_user_turn(data: dict, character: str, turn_index: int):
    """Create a separate playable timeline; never truncate the original chat.

    Only the selected user's turn and its predecessors are copied. Pinned
    memories can mention events later in the original timeline, so the branch
    deliberately starts with empty pinned memory; the original is untouched.
    """
    return _branch_at_turn(data, character, turn_index, player_only=True)


def branch_from_saved_turn(data: dict, character: str, turn_index: int):
    """Continue separately from a bookmarked player *or* character message."""
    return _branch_at_turn(data, character, turn_index, player_only=False)


def _branch_at_turn(data, character, turn_index, *, player_only):
    clean = validate_backup(data)
    if character not in clean["characters"]:
        raise ValueError("Персонаж не найден")
    messages = clean["characters"][character]["messages"]
    if type(turn_index) is not int or not 0 <= turn_index < len(messages):
        raise ValueError("Выбранная реплика не найдена")
    if player_only:
        if messages[turn_index]["role"] != "user":
            raise ValueError("Выбери реплику игрока для новой ветки")
        if turn_index == len(messages) - 1:
            raise ValueError("Для новой ветки выбери более раннюю реплику")
    occupied = {normalize("NFC", name.casefold()) for name in clean["characters"]}
    new_name = None
    for number in range(2, 202):
        suffix = f" (ветка {number})"
        candidate = character[:100 - len(suffix)].rstrip() + suffix
        if normalize("NFC", candidate.casefold()) not in occupied:
            new_name = candidate
            break
    if new_name is None:
        raise ValueError("Не удалось выбрать имя новой ветки")
    source = clean["characters"][character]
    copy = {**source, "memory": "", "messages": [dict(m) for m in messages[:turn_index + 1]]}
    clean["characters"][new_name] = copy
    encode_backup(clean)
    return clean, new_name


def fresh_story_from_card(data: dict, character: str, new_name: str):
    """Start with the reusable card, not the prior story or its context."""
    clean = validate_backup(data)
    if character not in clean["characters"]:
        raise ValueError("Персонаж не найден")
    if not isinstance(new_name, str):
        raise ValueError("Введите название новой истории")
    name = new_name.strip()
    if not name:
        raise ValueError("Введите название новой истории")
    key = normalize("NFC", name.casefold())
    if any(normalize("NFC", existing.casefold()) == key
           for existing in clean["characters"]):
        raise ValueError("Такое имя уже занято")
    source = clean["characters"][character]
    fields = ("description", "appearance", "greeting", "protocol", "lorebook")
    card = {field: source[field] for field in fields if field in source}
    clean["characters"][name] = {**card, "scenario": "", "memory": "", "messages": []}
    encode_backup(clean)
    return clean, name
