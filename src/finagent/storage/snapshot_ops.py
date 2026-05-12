"""User snapshot operations (sync)."""
from sqlalchemy import select

from finagent.storage.database import get_session
from finagent.storage.models import UserSnapshot


def save_snapshot(user_id: int, snapshot: str, trigger: str = "onboarding"):
    """Save a financial profile snapshot."""
    with get_session() as db:
        db.add(UserSnapshot(user_id=user_id, snapshot=snapshot, trigger=trigger))
        db.commit()


def get_latest_snapshot(user_id: int) -> str | None:
    """Get the most recent snapshot for a user."""
    with get_session() as db:
        row = db.execute(
            select(UserSnapshot)
            .where(UserSnapshot.user_id == user_id)
            .order_by(UserSnapshot.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        return row.snapshot if row else None


def clear_snapshots(user_id: int):
    """Clear all snapshots for a user."""
    from sqlalchemy import delete
    with get_session() as db:
        db.execute(delete(UserSnapshot).where(UserSnapshot.user_id == user_id))
        db.commit()
