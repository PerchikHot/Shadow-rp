"""Reject stale desktop AI replies after edits, imports or history changes.

The Android client performs the same snapshot check before saving a reply.
"""
CARD_FIELDS = ("description", "scenario", "memory", "appearance", "greeting", "protocol", "lorebook")


def card_context(card: dict) -> tuple:
    return tuple(card.get(field, "") for field in CARD_FIELDS)


def has_continuation_anchor(history: list[dict], greeting: str) -> bool:
    return (history[-1].get("role") == "assistant" if history
            else bool(greeting.strip()))


def can_apply_reply(snapshot: list[dict], current: list[dict] | None,
                    expected_context: tuple, actual_context: tuple, *,
                    continue_scene: bool = False) -> bool:
    if current != snapshot or actual_context != expected_context:
        return False
    if continue_scene:
        return has_continuation_anchor(snapshot, expected_context[CARD_FIELDS.index("greeting")])
    return bool(snapshot) and snapshot[-1].get("role") == "user"
