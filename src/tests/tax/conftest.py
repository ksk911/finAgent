"""Make the tax/ folder tests self-contained.

The tax computation tests operate purely on in-memory ``TaxFiling`` objects —
no database, no API layer, no ACP subprocess. The repo-wide
``tests/conftest.py`` installs three ``autouse`` fixtures (DB setup, auth
mocking, ACP-manager reset) that pull in ``finagent.api.*``, storage, and
asyncio for every test.

We override those three by name here, so under ``tests/tax/`` they become
no-ops. Result: ``pytest src/tests/tax`` runs the tax subsystem in isolation,
with zero dependency on the rest of the app. If a tax test ever genuinely
needs the DB, it should move out of this folder (it's an integration test, not
a unit test of the tax engine).
"""

import pytest


@pytest.fixture(autouse=True)
def test_db():
    """No-op: tax-folder tests never touch the database."""
    yield


@pytest.fixture(autouse=True)
def mock_auth():
    """No-op: tax-folder tests call functions directly, no auth boundary."""
    yield


@pytest.fixture(autouse=True)
def reset_acp_manager():
    """No-op: tax-folder tests never start an ACP subprocess."""
    yield
