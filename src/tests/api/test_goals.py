"""Unit tests for goals API endpoints.

Covers:
- POST /goals/suggest returns suggestions for a valid profile
- POST /goals/suggest is idempotent (calling twice returns same suggestions)
- POST /goals/suggest returns empty list when user has no profile
- POST /goals/{goal_id}/dismiss dismisses a suggested goal
- POST /goals/{goal_id}/dismiss rejects non-suggested goals (400)
- POST /goals/{goal_id}/dismiss returns 404 for non-existent goal

Requirements: 5.1, 5.7, 6.4, 6.7
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from finagent.main import app
from finagent.models.goal import Goal
from finagent.models.profile import UserProfile
from finagent.storage import save_profile, load_goals
from finagent.storage.goal_ops import save_goal

from tests.conftest import TEST_USER_ID


@pytest.fixture
def client():
    return TestClient(app)


def _make_profile(user_id: int = TEST_USER_ID, **kwargs) -> UserProfile:
    """Build a UserProfile with sensible defaults."""
    defaults = dict(
        user_id=user_id,
        age=30,
        marital_status="Single",
        kids=0,
        total_monthly_expenses=40_000,
        monthly_income=80_000,
        onboarding_complete=True,
    )
    defaults.update(kwargs)
    return UserProfile(**defaults)


# ---------------------------------------------------------------------------
# POST /goals/suggest
# ---------------------------------------------------------------------------

class TestSuggestEndpoint:
    """Tests for POST /goals/suggest (Requirements 5.1, 5.7)."""

    def test_returns_suggestions_for_valid_profile(self, client):
        """Endpoint returns non-empty suggestions when user has a profile."""
        profile = _make_profile(total_monthly_expenses=40_000)
        save_profile(profile)

        resp = client.post("/goals/suggest")

        assert resp.status_code == 200
        data = resp.json()
        assert "suggestions" in data
        assert len(data["suggestions"]) > 0

    def test_suggestion_fields_are_present(self, client):
        """Each suggestion has id, name, template, target_amount, target_date, why."""
        profile = _make_profile(total_monthly_expenses=40_000)
        save_profile(profile)

        resp = client.post("/goals/suggest")

        assert resp.status_code == 200
        for suggestion in resp.json()["suggestions"]:
            assert "id" in suggestion
            assert "name" in suggestion
            assert "template" in suggestion
            assert "target_amount" in suggestion
            assert "target_date" in suggestion
            assert "why" in suggestion

    def test_returns_empty_suggestions_when_no_profile(self, client):
        """Endpoint returns empty list when user has no profile."""
        # No profile saved — load_profile returns None
        resp = client.post("/goals/suggest")

        assert resp.status_code == 200
        data = resp.json()
        assert data == {"suggestions": []}

    def test_idempotent_same_count_on_second_call(self, client):
        """Calling /goals/suggest twice returns the same number of suggestions."""
        profile = _make_profile(total_monthly_expenses=40_000)
        save_profile(profile)

        resp1 = client.post("/goals/suggest")
        resp2 = client.post("/goals/suggest")

        assert resp1.status_code == 200
        assert resp2.status_code == 200
        assert len(resp1.json()["suggestions"]) == len(resp2.json()["suggestions"])

    def test_idempotent_same_ids_on_second_call(self, client):
        """Calling /goals/suggest twice returns the same goal IDs."""
        profile = _make_profile(total_monthly_expenses=40_000)
        save_profile(profile)

        resp1 = client.post("/goals/suggest")
        resp2 = client.post("/goals/suggest")

        ids1 = sorted(s["id"] for s in resp1.json()["suggestions"])
        ids2 = sorted(s["id"] for s in resp2.json()["suggestions"])
        assert ids1 == ids2

    def test_no_duplicate_goals_in_storage_after_two_calls(self, client):
        """Two calls to /goals/suggest do not create duplicate goals in storage."""
        profile = _make_profile(total_monthly_expenses=40_000)
        save_profile(profile)

        client.post("/goals/suggest")
        client.post("/goals/suggest")

        all_goals = load_goals(TEST_USER_ID)
        suggested = [g for g in all_goals if g.status == "suggested"]
        templates = [g.template for g in suggested]
        # No template should appear more than once
        assert len(templates) == len(set(templates))

    def test_emergency_fund_suggested_when_expenses_present(self, client):
        """Emergency fund is suggested when user has monthly expenses."""
        profile = _make_profile(total_monthly_expenses=50_000)
        save_profile(profile)

        resp = client.post("/goals/suggest")

        templates = [s["template"] for s in resp.json()["suggestions"]]
        assert "emergency" in templates

    def test_no_suggestions_when_no_expenses_and_no_other_criteria(self, client):
        """No suggestions when expenses=0 and no other criteria match."""
        # age >= 55, no expenses, single, no kids → nothing matches
        profile = _make_profile(age=60, marital_status="Single", kids=0,
                                total_monthly_expenses=0)
        save_profile(profile)

        resp = client.post("/goals/suggest")

        assert resp.status_code == 200
        assert resp.json() == {"suggestions": []}

    def test_suggestion_ids_are_integers(self, client):
        """Suggestion IDs are integers (database-assigned)."""
        profile = _make_profile(total_monthly_expenses=40_000)
        save_profile(profile)

        resp = client.post("/goals/suggest")

        for suggestion in resp.json()["suggestions"]:
            assert isinstance(suggestion["id"], int)
            assert suggestion["id"] > 0


# ---------------------------------------------------------------------------
# POST /goals/{goal_id}/dismiss
# ---------------------------------------------------------------------------

def _make_suggested_goal(user_id: int = TEST_USER_ID, **kwargs) -> Goal:
    """Create and persist a suggested goal, returning the saved Goal with its DB id."""
    defaults = dict(
        user_id=user_id,
        name="Emergency Fund",
        template="emergency",
        target_amount=240_000,
        target_date="2027-01-01",
        status="suggested",
        description="6 months of expenses",
    )
    defaults.update(kwargs)
    goal = Goal(**defaults)
    goal_id = save_goal(goal)
    goal.id = goal_id
    return goal


class TestDismissEndpoint:
    """Tests for POST /goals/{goal_id}/dismiss (Requirements 6.4, 6.7)."""

    def test_dismiss_valid_suggested_goal_returns_ok(self, client):
        """Dismissing a suggested goal returns 200 with status ok (Req 6.4)."""
        goal = _make_suggested_goal()

        resp = client.post(f"/goals/{goal.id}/dismiss")

        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}

    def test_dismiss_sets_goal_status_to_dismissed(self, client):
        """After dismissal, the goal's status in storage is 'dismissed' (Req 6.4)."""
        goal = _make_suggested_goal()

        client.post(f"/goals/{goal.id}/dismiss")

        all_goals = load_goals(TEST_USER_ID)
        dismissed_goal = next((g for g in all_goals if g.id == goal.id), None)
        assert dismissed_goal is not None
        assert dismissed_goal.status == "dismissed"

    def test_dismiss_rejects_active_goal_with_400(self, client):
        """Dismissing an active goal returns 400 (Req 6.7)."""
        active_goal = Goal(
            user_id=TEST_USER_ID,
            name="Retirement",
            template="retirement",
            target_amount=10_000_000,
            target_date="2055-01-01",
            status="active",
        )
        goal_id = save_goal(active_goal)

        resp = client.post(f"/goals/{goal_id}/dismiss")

        assert resp.status_code == 400
        assert "suggested" in resp.json()["detail"].lower()

    def test_dismiss_rejects_already_dismissed_goal_with_400(self, client):
        """Dismissing an already-dismissed goal returns 400 (Req 6.7)."""
        dismissed_goal = Goal(
            user_id=TEST_USER_ID,
            name="Emergency Fund",
            template="emergency",
            target_amount=240_000,
            target_date="2027-01-01",
            status="dismissed",
        )
        goal_id = save_goal(dismissed_goal)

        resp = client.post(f"/goals/{goal_id}/dismiss")

        assert resp.status_code == 400
        assert "suggested" in resp.json()["detail"].lower()

    def test_dismiss_nonexistent_goal_returns_404(self, client):
        """Dismissing a goal that doesn't exist returns 404 (Req 6.4)."""
        resp = client.post("/goals/99999/dismiss")

        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()

    def test_dismiss_goal_belonging_to_other_user_returns_404(self, client):
        """A goal owned by another user is not visible — returns 404."""
        other_user_id = 999
        other_goal = Goal(
            user_id=other_user_id,
            name="Emergency Fund",
            template="emergency",
            target_amount=240_000,
            target_date="2027-01-01",
            status="suggested",
        )
        goal_id = save_goal(other_goal)

        # TEST_USER_ID (888) tries to dismiss a goal owned by user 999
        resp = client.post(f"/goals/{goal_id}/dismiss")

        assert resp.status_code == 404
