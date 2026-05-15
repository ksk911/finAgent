"""Smoke test: goal_manage MCP tool — create, update, link, delete.

Uses the shared test_db fixture from conftest.py (autouse) which provides
a fresh SQLite file-based DB with Alembic migrations applied.
"""
import os
import pytest

from finagent.storage import save_goal, load_goals, load_assets
from finagent.agent.hmac_envelope import make_envelope
from finagent.mcp_server.tools.goal_manage import goal_manage
from finagent.models.goal import Goal

# The conftest test_db fixture creates user_id=1 (via get_or_create_user).
# We use that same user for all tests.
TEST_USER_ID = 1


@pytest.fixture(autouse=True)
def set_mcp_secret(monkeypatch):
    """Ensure ARTH_MCP_SECRET is set for HMAC envelope operations."""
    monkeypatch.setenv("ARTH_MCP_SECRET", "test-secret-at-least-16-bytes!!")


def _envelope(user_id=TEST_USER_ID, conversation_id=1):
    secret = os.environ["ARTH_MCP_SECRET"].encode()
    return make_envelope(secret, user_id, conversation_id)


class TestGoalManageCreate:
    def test_create_custom_goal(self):
        result = goal_manage(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            action="create",
            goal_name="Travel to Japan",
            target_amount=500000,
            target_date="2027-03-01",
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert result["agent_summary"].startswith("Goal 'Travel to Japan' created")
        assert result["ui_component"] == "goal_card"
        assert result["ui_data"]["target_amount"] == 500000
        assert result["ui_data"]["template"] == "travel"

    def test_create_missing_name(self):
        result = goal_manage(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            action="create",
            goal_name="",
        )
        assert result["error"] is True
        assert "Missing goal_name" in result["message"]

    def test_create_no_amount_no_profile(self):
        result = goal_manage(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            action="create",
            goal_name="Retirement",
        )
        # No profile → can't calculate → needs target_amount
        assert result["error"] is True
        assert "Could not calculate" in result["message"]


class TestGoalManageUpdate:
    def test_update_goal(self):
        # Create a goal first
        goal = Goal(user_id=TEST_USER_ID, name="House", template="house",
                    target_amount=5000000, target_date="2030-01-01")
        goal_id = save_goal(goal)

        result = goal_manage(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            action="update",
            goal_id=goal_id,
            target_amount=6000000,
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert "6,000,000" in result["agent_summary"]
        assert result["ui_data"]["target_amount"] == 6000000

    def test_update_missing_id(self):
        result = goal_manage(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            action="update",
            goal_name="House",
        )
        assert result["error"] is True
        assert "goal_id is required" in result["message"]

    def test_update_not_found(self):
        result = goal_manage(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            action="update",
            goal_id=9999,
        )
        assert result["error"] is True
        assert "not found" in result["message"]


class TestGoalManageDelete:
    def test_delete_goal(self):
        goal = Goal(user_id=TEST_USER_ID, name="Car", template="car",
                    target_amount=1000000, target_date="2028-01-01")
        goal_id = save_goal(goal)

        result = goal_manage(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            action="delete",
            goal_id=goal_id,
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert f"#{goal_id} deleted" in result["agent_summary"]
        # Verify it's gone
        assert load_goals(TEST_USER_ID) == []

    def test_delete_not_found(self):
        result = goal_manage(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            action="delete",
            goal_id=9999,
        )
        assert result["error"] is True


class TestGoalManageLink:
    def test_link_missing_goal_name(self):
        result = goal_manage(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            action="link",
            link_asset_type="fd",
        )
        assert result["error"] is True
        assert "goal_name is required" in result["message"]

    def test_link_invalid_asset_type(self):
        goal = Goal(user_id=TEST_USER_ID, name="Emergency", template="emergency",
                    target_amount=300000, target_date="2026-01-01")
        save_goal(goal)

        result = goal_manage(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            action="link",
            goal_name="emergency",
            link_asset_type="crypto",
        )
        assert result["error"] is True
        assert "Unknown asset type" in result["message"]

    def test_link_no_assets(self):
        goal = Goal(user_id=TEST_USER_ID, name="Emergency", template="emergency",
                    target_amount=300000, target_date="2026-01-01")
        save_goal(goal)

        result = goal_manage(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            action="link",
            goal_name="emergency",
            link_asset_type="fd",
        )
        assert result["error"] is True
        assert "No fd assets found" in result["message"]


class TestGoalManageAuth:
    def test_missing_envelope(self):
        result = goal_manage(
            envelope=None,
            user_id=TEST_USER_ID,
            action="create",
            goal_name="Test",
        )
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_wrong_user_id(self):
        result = goal_manage(
            envelope=_envelope(user_id=TEST_USER_ID),
            user_id=999,  # mismatch
            action="create",
            goal_name="Test",
        )
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_invalid_action(self):
        result = goal_manage(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            action="explode",
        )
        assert result["error"] is True
        assert "Unknown action" in result["message"]
