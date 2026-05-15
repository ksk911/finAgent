"""Legacy compatibility shims for the old message API.

These functions accept ``user_id`` (the old signature) and internally resolve
the user's active conversation via ``get_active_conversation``. They exist so
the legacy regex chat path keeps working until Milestone D cutover.

DEPRECATED — all callers should migrate to the conversation-keyed API in
``message_ops`` and pass ``conversation_id`` directly.
"""
from __future__ import annotations

from finagent.storage.message_ops import (
    get_active_conversation,
    load_messages,
    save_message as _save_message_new,
    clear_messages,
)


def save_message_legacy(
    user_id: int, role: str, content: str, meta: dict | None = None
) -> int:
    """Save a message using the old (user_id, role, content, meta) signature.

    Resolves the user's active conversation and delegates to the new
    ``save_message(conversation_id, ...)`` API.
    """
    conversation_id = get_active_conversation(user_id)
    return _save_message_new(conversation_id, role, content, meta)


def load_conversation(user_id: int, limit: int = 20) -> list[dict]:
    """Load recent messages for a user's active conversation.

    Returns messages in chronological order (oldest first).
    """
    conversation_id = get_active_conversation(user_id)
    return load_messages(conversation_id, limit=limit)


def clear_conversation(user_id: int) -> None:
    """Clear all messages for a user. Legacy compatibility."""
    clear_messages(user_id)
