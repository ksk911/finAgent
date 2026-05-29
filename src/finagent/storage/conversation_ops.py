"""Conversation lifecycle operations (sync).

Public API:
    create_conversation  – insert a new conversation row
    list_conversations   – list conversations for a user (excludes archived by default)
    get_conversation     – fetch a single conversation by id
    set_acp_session_id   – bind a kiro-cli ACP session to a conversation
    archive_conversation – soft-delete by setting archived_at
    touch_conversation   – update last_message_at to now

All functions go through get_session() and SQLAlchemy ORM. No raw SQL.
"""
from datetime import datetime, timezone

from sqlalchemy import case, select

from finagent.storage.database import get_session
from finagent.storage.models import Conversation


def create_conversation(user_id: int, title: str | None = None) -> Conversation:
    """Create a new conversation owned by *user_id*.

    The conversation starts with ``acp_session_id`` unset (NULL) — it is
    populated on the first chat turn when Kiro_CLI returns a session id.

    Returns the persisted Conversation instance (with ``id`` populated).
    """
    with get_session() as db:
        conv = Conversation(user_id=user_id, title=title)
        db.add(conv)
        db.commit()
        db.refresh(conv)
        # Expunge so the object is usable outside the session
        db.expunge(conv)
        return conv


def list_conversations(
    user_id: int, include_archived: bool = False
) -> list[Conversation]:
    """Return conversations owned by *user_id*.

    By default, archived conversations (those with ``archived_at`` set) are
    excluded.  Results are ordered by ``last_message_at`` descending (most
    recently active first), with conversations that have never received a
    message sorted by ``created_at`` descending.
    """
    with get_session() as db:
        stmt = select(Conversation).where(Conversation.user_id == user_id)

        if not include_archived:
            stmt = stmt.where(Conversation.archived_at.is_(None))

        # Order: most recently active first; fall back to created_at for new
        # conversations that haven't received a message yet.
        stmt = stmt.order_by(
            case((Conversation.last_message_at.is_(None), 1), else_=0),
            Conversation.last_message_at.desc(),
            Conversation.created_at.desc(),
        )

        rows = db.execute(stmt).scalars().all()
        # Expunge so objects are usable outside the session
        for row in rows:
            db.expunge(row)
        return list(rows)


def get_conversation(conversation_id: int) -> Conversation | None:
    """Fetch a single conversation by its primary key.

    Returns None if no conversation with that id exists.
    """
    with get_session() as db:
        conv = db.get(Conversation, conversation_id)
        if conv is not None:
            db.expunge(conv)
        return conv


def set_acp_session_id(conversation_id: int, acp_session_id: str) -> None:
    """Bind an ACP session id to a conversation.

    Called when the first turn on a conversation triggers ``session/new`` on
    Kiro_CLI and we receive the session identifier back.
    """
    with get_session() as db:
        conv = db.get(Conversation, conversation_id)
        if conv is None:
            raise ValueError(f"Conversation {conversation_id} not found")
        conv.acp_session_id = acp_session_id
        db.commit()


def archive_conversation(conversation_id: int) -> None:
    """Soft-delete a conversation by setting ``archived_at`` to now.

    Archived conversations are excluded from the default list returned by
    ``list_conversations``.
    """
    with get_session() as db:
        conv = db.get(Conversation, conversation_id)
        if conv is None:
            raise ValueError(f"Conversation {conversation_id} not found")
        conv.archived_at = datetime.now(timezone.utc)
        db.commit()


def touch_conversation(conversation_id: int) -> None:
    """Update ``last_message_at`` to the current time.

    Called after persisting a new message so the conversation list stays
    sorted by recency.
    """
    with get_session() as db:
        conv = db.get(Conversation, conversation_id)
        if conv is None:
            raise ValueError(f"Conversation {conversation_id} not found")
        conv.last_message_at = datetime.now(timezone.utc)
        db.commit()



def set_context_hash(conversation_id: int, context_hash: str) -> None:
    """Persist the SHA1 hash of the last primed context block for a conversation."""
    with get_session() as db:
        conv = db.get(Conversation, conversation_id)
        if conv is None:
            raise ValueError(f"Conversation {conversation_id} not found")
        conv.context_hash = context_hash
        db.commit()