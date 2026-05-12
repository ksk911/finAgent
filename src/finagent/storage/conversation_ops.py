"""Conversation history operations (sync)."""
from sqlalchemy import select, delete

from finagent.storage.database import get_session
from finagent.storage.models import Conversation


def save_message(user_id: int, role: str, content: str, meta: dict = None):
    """Save a chat message."""
    with get_session() as db:
        db.add(Conversation(user_id=user_id, role=role, content=content, meta=meta or {}))
        db.commit()


def load_conversation(user_id: int, limit: int = 20) -> list[dict]:
    """Load recent conversation history."""
    with get_session() as db:
        rows = db.execute(
            select(Conversation)
            .where(Conversation.user_id == user_id)
            .order_by(Conversation.created_at.desc())
            .limit(limit)
        ).scalars().all()
        # Return in chronological order
        return [{"role": r.role, "content": r.content, "metadata": r.meta or {}} for r in reversed(rows)]


def clear_conversation(user_id: int):
    """Clear conversation history for a user."""
    with get_session() as db:
        db.execute(delete(Conversation).where(Conversation.user_id == user_id))
        db.commit()
