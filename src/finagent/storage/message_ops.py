"""Message persistence operations (sync).

Public API:
    save_message             – persist a message to a conversation
    update_message           – update an existing message in-place (incremental save)
    load_messages            – load messages for a conversation (chronological)
    last_messages_for_user   – load recent messages across a user's conversations
                               (for session-loss-recovery summarisation)
    get_active_conversation  – temporary helper: resolve the current user's default
                               conversation (creates one if needed). Used by the legacy
                               regex path until Milestone D cutover.
    clear_messages           – delete all messages for a user (legacy compat)

All functions go through get_session() and SQLAlchemy ORM. No raw SQL.
"""
from __future__ import annotations

from sqlalchemy import case, select

from finagent.storage.database import get_session
from finagent.storage.models import Conversation, Message


def save_message(
    conversation_id: int, role: str, content: str, meta: dict | None = None
) -> int:
    """Persist a message to the given conversation.

    Also touches the conversation's ``last_message_at`` timestamp.

    Returns the new message's primary key (``id``).
    """
    with get_session() as db:
        # Resolve user_id from the conversation
        conv = db.get(Conversation, conversation_id)
        if conv is None:
            raise ValueError(f"Conversation {conversation_id} not found")

        msg = Message(
            user_id=conv.user_id,
            conversation_id=conversation_id,
            role=role,
            content=content,
            meta=meta or {},
        )
        db.add(msg)

        # Touch conversation's last_message_at
        from datetime import datetime, timezone

        conv.last_message_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(msg)
        return msg.id


def update_message(
    message_id: int, content: str, meta: dict | None = None
) -> None:
    """Update an existing message's content and metadata in-place.

    Used for incremental persistence: the streaming loop pre-creates a
    placeholder assistant message and periodically flushes accumulated
    text into it so that data survives abrupt server shutdowns.
    """
    with get_session() as db:
        msg = db.get(Message, message_id)
        if msg is None:
            return  # silently skip — row may have been deleted
        msg.content = content
        if meta is not None:
            msg.meta = meta
        # Also touch the conversation timestamp
        conv = db.get(Conversation, msg.conversation_id)
        if conv is not None:
            from datetime import datetime, timezone
            conv.last_message_at = datetime.now(timezone.utc)
        db.commit()


def load_messages(conversation_id: int, limit: int = 100) -> list[dict]:
    """Load the most recent messages for a conversation in chronological order.

    Uses a subquery to grab the newest *limit* rows (by created_at DESC),
    then re-sorts them ascending so the caller gets chronological order.

    Returns a list of dicts with keys: role, content, metadata.
    """
    with get_session() as db:
        # Inner query: grab the newest `limit` rows
        newest = (
            select(Message.id)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(limit)
            .subquery()
        )
        # Outer query: fetch full rows for those IDs, sorted chronologically
        stmt = (
            select(Message)
            .where(Message.id.in_(select(newest.c.id)))
            .order_by(Message.created_at.asc())
        )
        rows = db.execute(stmt).scalars().all()
        return [
            {"role": r.role, "content": r.content, "metadata": r.meta or {}}
            for r in rows
            # Skip empty placeholder rows from incremental-save pre-creation
            if not (r.role == "assistant" and not r.content)
        ]


def last_messages_for_user(
    user_id: int, conversation_id: int, limit: int = 10
) -> list[dict]:
    """Load the most recent messages for a user within a specific conversation.

    Used for session-loss-recovery summarisation: when an ACP session is lost
    and a fresh one is created, the last N messages can be injected into the
    prompt as ``<earlier_turns>...</earlier_turns>`` so the agent has context.

    Returns messages in chronological order (oldest first within the window).
    """
    with get_session() as db:
        stmt = (
            select(Message)
            .where(
                Message.user_id == user_id,
                Message.conversation_id == conversation_id,
            )
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
        rows = db.execute(stmt).scalars().all()
        # Reverse to chronological order
        return [
            {"role": r.role, "content": r.content, "metadata": r.meta or {}}
            for r in reversed(rows)
        ]


# ---------------------------------------------------------------------------
# Temporary helpers for the legacy regex path (removed in Milestone D)
# ---------------------------------------------------------------------------


def get_active_conversation(user_id: int) -> int:
    """Resolve the user's active (default) conversation, creating one if needed.

    This is a **temporary bridge** so the legacy regex chat path can keep
    working on the new schema without requiring a ``conversation_id`` from the
    caller. It returns the ``id`` of the most recently active non-archived
    conversation, or creates a new "Default" conversation if none exists.

    Removed in Milestone D when all callers pass ``conversation_id`` explicitly.
    """
    with get_session() as db:
        stmt = (
            select(Conversation)
            .where(
                Conversation.user_id == user_id,
                Conversation.archived_at.is_(None),
            )
            .order_by(
                case((Conversation.last_message_at.is_(None), 1), else_=0),
                Conversation.last_message_at.desc(),
                Conversation.created_at.desc(),
            )
            .limit(1)
        )
        conv = db.execute(stmt).scalars().first()
        if conv is not None:
            return conv.id

    # No conversation exists — create a default one
    from finagent.storage.conversation_ops import create_conversation

    new_conv = create_conversation(user_id, title="Default")
    return new_conv.id


def clear_messages(user_id: int) -> None:
    """Delete all messages for a user. Legacy compatibility helper."""
    from sqlalchemy import delete as sa_delete

    with get_session() as db:
        db.execute(sa_delete(Message).where(Message.user_id == user_id))
        db.commit()


def clear_conversations(user_id: int) -> None:
    """Delete all messages and conversations for a user."""
    from sqlalchemy import delete as sa_delete

    with get_session() as db:
        db.execute(sa_delete(Message).where(Message.user_id == user_id))
        db.execute(sa_delete(Conversation).where(Conversation.user_id == user_id))
        db.commit()
