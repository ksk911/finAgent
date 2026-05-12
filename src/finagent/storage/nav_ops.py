"""NAV cache operations (sync)."""
from sqlalchemy import select

from finagent.storage.database import get_session
from finagent.storage.models import NAVCache


def get_cached_nav(amfi_code: str) -> dict | None:
    """Get cached NAV data for a fund."""
    with get_session() as db:
        row = db.execute(select(NAVCache).where(NAVCache.amfi_code == amfi_code)).scalar_one_or_none()
        if not row:
            return None
        return {"nav": row.nav, "expense_ratio": row.expense_ratio, "scheme_name": row.scheme_name}


def save_cached_nav(amfi_code: str, nav: float, scheme_name: str = "", expense_ratio: float = 0):
    """Save or update cached NAV."""
    with get_session() as db:
        existing = db.execute(select(NAVCache).where(NAVCache.amfi_code == amfi_code)).scalar_one_or_none()
        if existing:
            existing.nav = nav
            existing.expense_ratio = expense_ratio
            if scheme_name:
                existing.scheme_name = scheme_name
        else:
            db.add(NAVCache(amfi_code=amfi_code, nav=nav, expense_ratio=expense_ratio, scheme_name=scheme_name))
        db.commit()
