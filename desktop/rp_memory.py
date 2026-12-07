"""Player-approved, verbatim RP scene memory for cross-platform cards.

No automatic summaries or inferred personal facts: only a completed exchange
the player explicitly chooses to pin becomes persistent character memory.
"""
from __future__ import annotations

MAX_PINNED_MEMORY = 4000
MAX_QUOTE = 500


def _quote(text: str) -> str:
    """Indent continuation lines so a quote cannot spoof a speaker header."""
    # Unicode line separators also render as new lines in many chat views.
    # Strip bidi formatting controls that could visually reverse speaker tags.
    sanitized = (text.strip().replace("\r\n", "\n")
                 .replace("\r", "\n").replace("\u0085", "\n")
                 .replace("\u2028", "\n").replace("\u2029", "\n"))
    # Remove invisible control characters that can visually alter speaker
    # attribution. Preserve ordinary line breaks and the Unicode characters
    # of the roleplay itself. Keep this identical to Android's quote().
    sanitized = sanitized.replace("\t", " ")
    sanitized = sanitized.translate({code: None for code in
        (*range(0x00, 0x09), *range(0x0B, 0x0D),
         *range(0x0E, 0x20), 0x7F, 0x200B, 0xFEFF,
         *range(0x202A, 0x202F), *range(0x2066, 0x206A))})
    return sanitized.strip()[:MAX_QUOTE].replace("\n", "\n│ ")


def pin_last_exchange(memory: str, messages: list[dict]) -> str:
    if not isinstance(memory, str) or len(memory) > MAX_PINNED_MEMORY:
        raise ValueError("Память слишком длинная; отредактируй её вручную.")
    if not isinstance(messages, list) or len(messages) < 2:
        raise ValueError("Для закрепления нужна завершённая сцена из двух реплик.")
    user, assistant = messages[-2:]
    if (not isinstance(user, dict) or not isinstance(assistant, dict)
            or user.get("role") != "user" or assistant.get("role") != "assistant"
            or not isinstance(user.get("content"), str)
            or not isinstance(assistant.get("content"), str)
            or not user["content"].strip() or not assistant["content"].strip()):
        raise ValueError("Последняя сцена ещё не завершена ответом персонажа.")
    player_quote = _quote(user["content"])
    character_quote = _quote(assistant["content"])
    if not player_quote.strip() or not character_quote.strip():
        raise ValueError("Пустую после очистки сцену нельзя закрепить.")
    note = (
        "Сцена, подтверждённая игроком (дословные фрагменты):\n"
        "Игрок: " + player_quote + "\n"
        "Персонаж: " + character_quote
    )
    if note in memory:
        return memory
    updated = memory.rstrip() + ("\n\n" if memory.strip() else "") + note
    if len(updated) > MAX_PINNED_MEMORY:
        raise ValueError("Память заполнена. Сократи старые записи перед добавлением сцены.")
    return updated


def exchange_at(messages: list[dict], index: int) -> list[dict]:
    """Return only the adjacent player and first character reply at a saved turn."""
    if (not isinstance(messages, list) or type(index) is not int
            or not 0 <= index < len(messages) or not isinstance(messages[index], dict)):
        raise ValueError("Выбери сохранённую реплику из завершённой сцены.")
    role = messages[index].get("role")
    if role not in ("user", "assistant"):
        raise ValueError("Выбери реплику игрока или персонажа.")
    start = index if role == "user" else index - 1
    if not 0 <= start < len(messages) - 1:
        raise ValueError("У этой реплики нет соседней реплики для закрепления.")
    pair = messages[start:start + 2]
    # Use the same validation and limits as the existing pin action.
    pin_last_exchange("", pair)
    return pair
