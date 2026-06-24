"""Shared test fixtures for all test modules."""
import os
import sys
from pathlib import Path

import pytest

# Ensure finagent package is importable from any test subfolder
sys.path.insert(0, str(Path(__file__).parent.parent))

TEST_USER_ID = 888


@pytest.fixture(autouse=True)
def reset_acp_manager():
    """Reset the per-agent ACPManager registries between tests.

    Each test gets a fresh DB, so ACP sessions from prior tests are invalid.
    Resetting forces a new subprocess + session on the next test that needs it.
    """
    yield
    import finagent.api.chat as _chat
    import asyncio
    for mgr in list(getattr(_chat, "_acp_managers", {}).values()):
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop.create_task(mgr.shutdown())
            else:
                loop.run_until_complete(mgr.shutdown())
        except Exception:
            pass
    _chat._acp_managers = {}
    _chat._conversation_routers = {}


@pytest.fixture(autouse=True)
def test_db(tmp_path, monkeypatch):
    """Use a fresh SQLite database for each test.

    Sets DATABASE_URL to a temp file and reinitializes the engine.
    """
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")

    from finagent.storage.database import reset_engine, init_db
    reset_engine()
    init_db()

    # Create a test user with active access so auth doesn't block
    from finagent.storage import get_or_create_user, set_user_access_status
    uid = get_or_create_user("test-google-id", "test@arth.local", "Test User")
    set_user_access_status(uid, "active")

    yield db_path

    reset_engine()


@pytest.fixture(autouse=True)
def mock_auth(monkeypatch):
    """Bypass auth globally — all requests resolve to TEST_USER_ID.

    Patches get_user_id in deps AND all consuming modules so the local
    reference is also overridden. Sets DEV_MODE so require_auth skips
    access_status checks.
    """
    monkeypatch.setenv("DEV_MODE", "1")
    monkeypatch.setattr("finagent.api.deps._DEV_MODE", True)

    # Patch get_user_id in deps (source) and all modules that import it
    _mock_get_user_id = lambda r: TEST_USER_ID
    monkeypatch.setattr("finagent.api.deps.get_user_id", _mock_get_user_id)
    monkeypatch.setattr("finagent.api.profile.get_user_id", _mock_get_user_id)
    monkeypatch.setattr("finagent.api.chat.get_user_id", _mock_get_user_id)
    monkeypatch.setattr("finagent.api.holdings.get_user_id", _mock_get_user_id)
    monkeypatch.setattr("finagent.api.goals.get_user_id", _mock_get_user_id)
    monkeypatch.setattr("finagent.api.overview.get_user_id", _mock_get_user_id)
