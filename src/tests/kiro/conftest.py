"""Conftest for agent tests — override autouse fixtures that need DB/alembic."""

import pytest


@pytest.fixture(autouse=True)
def test_db():
    """Override the global test_db fixture — agent tests don't need a database."""
    yield None


@pytest.fixture(autouse=True)
def mock_auth():
    """Override the global mock_auth fixture — agent tests don't need auth."""
    yield None
