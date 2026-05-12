"""User CRUD operations."""
import logging
import os
import secrets

from sqlalchemy import select, update

from finagent.storage.database import get_session
from finagent.storage.models import User, InviteCode

log = logging.getLogger("finagent.storage")

_DEV_MODE = os.environ.get("DEV_MODE", "").lower() in ("1", "true")


def get_or_create_user(google_id: str, email: str = "", name: str = "", picture: str = "") -> int:
    """Get existing user or create new one. Returns user_id."""
    with get_session() as db:
        user = db.execute(select(User).where(User.google_id == google_id)).scalar_one_or_none()
        if user:
            user.email = email
            user.name = name
            user.picture = picture
            db.commit()
            return user.id
        access = "active" if _DEV_MODE else "waitlist"
        new_user = User(google_id=google_id, email=email, name=name, picture=picture, access_status=access)
        db.add(new_user)
        db.commit()
        db.refresh(new_user)
        log.info(f"Created user {new_user.id} with access={access}")
        return new_user.id


def get_user_name(user_id: int) -> str:
    """Get user's display name."""
    with get_session() as db:
        user = db.get(User, user_id)
        return user.name if user and user.name else ""


def get_user_access_status(user_id: int) -> str:
    """Returns 'waitlist', 'active', or 'blocked'."""
    with get_session() as db:
        user = db.get(User, user_id)
        return user.access_status if user and user.access_status else "waitlist"


def set_user_access_status(user_id: int, status: str) -> None:
    """Update user access status."""
    with get_session() as db:
        db.execute(update(User).where(User.id == user_id).values(access_status=status))
        db.commit()


def list_waitlist_users() -> list[dict]:
    """List all users on the waitlist."""
    with get_session() as db:
        users = db.execute(
            select(User).where(User.access_status == "waitlist").order_by(User.created_at)
        ).scalars().all()
        return [{"id": u.id, "email": u.email, "name": u.name, "created_at": str(u.created_at)} for u in users]


def redeem_invite_code(code: str, user_id: int) -> bool:
    """Redeem an invite code. Returns True if successful."""
    with get_session() as db:
        invite = db.execute(select(InviteCode).where(InviteCode.code == code)).scalar_one_or_none()
        if not invite or invite.used_count >= invite.max_uses:
            return False
        invite.used_count += 1
        db.execute(update(User).where(User.id == user_id).values(access_status="active"))
        db.commit()
        return True


def create_invite_codes(count: int = 5, max_uses: int = 1, note: str = "") -> list[str]:
    """Generate invite codes."""
    with get_session() as db:
        codes = []
        for _ in range(count):
            code = f"ARTH-{secrets.token_hex(3).upper()}"
            db.add(InviteCode(code=code, max_uses=max_uses, note=note))
            codes.append(code)
        db.commit()
        return codes


def list_invite_codes() -> list[dict]:
    """List all invite codes."""
    with get_session() as db:
        codes = db.execute(select(InviteCode)).scalars().all()
        return [{"code": c.code, "max_uses": c.max_uses, "used_count": c.used_count, "note": c.note, "created_at": str(c.created_at)} for c in codes]
