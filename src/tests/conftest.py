"""Shared test fixtures for all test modules."""
import os
import sys
from pathlib import Path

import pytest

# Ensure finagent package is importable from any test subfolder
sys.path.insert(0, str(Path(__file__).parent.parent))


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

    yield db_path

    reset_engine()
