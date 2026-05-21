"""Database engine and session management (sync SQLAlchemy + Alembic migrations).

Supports both SQLite (local) and PostgreSQL (Supabase/production).
Backend is selected via DATABASE_URL environment variable.
"""
import logging
import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session

from finagent.storage.models import Base

log = logging.getLogger("finagent.storage")

_engine = None
_SessionFactory = None

# Path to alembic.ini (lives at src/alembic.ini)
_ALEMBIC_INI = Path(__file__).parent.parent.parent / "alembic.ini"


def _get_database_url() -> str:
    """Resolve database URL from env or default to local SQLite.

    Priority:
      1. DATABASE_URL env var (supports both sqlite:/// and postgresql://)
      2. Default: SQLite file at src/data/finagent.db
    """
    url = os.environ.get("DATABASE_URL", "")
    if url:
        return url
    # Default: SQLite in src/data/
    db_dir = Path(__file__).parent.parent.parent / "data"
    db_dir.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{db_dir / 'finagent.db'}"


def get_engine():
    """Get or create the SQLAlchemy engine."""
    global _engine
    if _engine is None:
        url = _get_database_url()
        connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        _engine = create_engine(url, connect_args=connect_args, echo=False)
        log.info(f"[storage] Engine created: {url.split('?')[0]}")
    return _engine


def get_session() -> Session:
    """Get a new database session."""
    global _SessionFactory
    if _SessionFactory is None:
        _SessionFactory = sessionmaker(bind=get_engine())
    return _SessionFactory()


def init_db():
    """Run Alembic migrations to bring the database to the latest schema.

    Works identically for SQLite and PostgreSQL — Alembic handles dialect
    differences via batch mode (render_as_batch=True in env.py).

    Falls back to metadata.create_all() if alembic.ini is not found
    (e.g., packaged distributions without migration files).
    """
    if _ALEMBIC_INI.exists():
        _run_migrations()
    else:
        # Fallback: create tables directly (no version tracking)
        engine = get_engine()
        Base.metadata.create_all(engine)
        log.info("[storage] Database initialized (create_all fallback)")


def _run_migrations():
    """Execute Alembic upgrade to head."""
    from alembic.config import Config
    from alembic import command

    alembic_cfg = Config(str(_ALEMBIC_INI))
    # Override sqlalchemy.url so Alembic uses the same resolved URL
    alembic_cfg.set_main_option("sqlalchemy.url", _get_database_url())
    # Ensure script_location is absolute so migrations work regardless of cwd
    alembic_dir = _ALEMBIC_INI.parent / "alembic"
    alembic_cfg.set_main_option("script_location", str(alembic_dir))
    command.upgrade(alembic_cfg, "head")
    log.info("[storage] Database migrated to head")


def reset_engine():
    """Reset engine and session factory (for testing)."""
    global _engine, _SessionFactory
    if _engine:
        _engine.dispose()
    _engine = None
    _SessionFactory = None


def close_engine():
    """Dispose of the engine."""
    global _engine
    if _engine:
        _engine.dispose()
        _engine = None
