"""Unit tests for updated /overview response fields.

Covers:
- has_income is True when profile.monthly_income > 0, False when 0 or None
- has_goals is True when at least one goal with status="active" exists, False otherwise
- suggested_goals contains only goals with status="suggested" (not "active" or "dismissed")

Requirements: 7.1
"""
from __future__ import annotations

from datetime import date, timedelta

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


def _future_date(years: int = 2) -> str:
    return (date.today() + timedelta(days=365 * years)).isoformat()


def _make_profile(**kwargs) -> UserProfile:
    defaults = dict(
        user_id=TEST_USER_ID,
        age=30,
        monthly_income=80_000,
        total_monthly_expenses=40_000,
        onboarding_complete=True,
    )
    defaults.update(kwargs)
    return UserProfile(**defaults)


def _make_goal(status: str = "active", template: str = "emergency", **kwargs) -> Goal:
    defaults = dict(
        user_id=TEST_USER_ID,
        name=f"{status.capitalize()} Goal",
        template=template,
        target_amount=100_000,
        target_date=_future_date(),
        status=status,
    )
    defaults.update(kwargs)
    return Goal(**defaults)


# ---------------------------------------------------------------------------
# has_income flag
# ---------------------------------------------------------------------------

class TestHasIncomeFlag:
    """Tests for has_income in /overview response (Requirement 7.1)."""

    def test_has_income_true_when_monthly_income_positive(self, client):
        """has_income is True when profile.monthly_income > 0."""
        save_profile(_make_profile(monthly_income=50_000))

        resp = client.get("/overview")

        assert resp.status_code == 200
        assert resp.json()["has_income"] is True

    def test_has_income_false_when_monthly_income_is_zero(self, client):
        """has_income is False when profile.monthly_income == 0."""
        save_profile(_make_profile(monthly_income=0))

        resp = client.get("/overview")

        assert resp.status_code == 200
        assert resp.json()["has_income"] is False

    def test_has_income_false_when_no_profile(self, client):
        """has_income is False when no profile exists."""
        # No profile saved — load_profile returns None
        resp = client.get("/overview")

        assert resp.status_code == 200
        assert resp.json()["has_income"] is False

    def test_has_income_true_for_minimum_positive_income(self, client):
        """has_income is True even for income of 1 (boundary value)."""
        save_profile(_make_profile(monthly_income=1))

        resp = client.get("/overview")

        assert resp.status_code == 200
        assert resp.json()["has_income"] is True

    def test_has_income_false_when_monthly_income_is_none(self, client):
        """has_income is False when profile.monthly_income is None."""
        save_profile(_make_profile(monthly_income=None))

        resp = client.get("/overview")

        assert resp.status_code == 200
        assert resp.json()["has_income"] is False


# ---------------------------------------------------------------------------
# has_goals flag
# ---------------------------------------------------------------------------

class TestHasGoalsFlag:
    """Tests for has_goals in /overview response (Requirement 7.1)."""

    def test_has_goals_true_when_active_goal_exists(self, client):
        """has_goals is True when at least one goal with status='active' exists."""
        save_goal(_make_goal(status="active"))

        resp = client.get("/overview")

        assert resp.status_code == 200
        assert resp.json()["has_goals"] is True

    def test_has_goals_false_when_no_goals(self, client):
        """has_goals is False when no goals exist at all."""
        resp = client.get("/overview")

        assert resp.status_code == 200
        assert resp.json()["has_goals"] is False

    def test_has_goals_false_when_only_suggested_goals(self, client):
        """has_goals is False when only suggested goals exist (not active)."""
        save_goal(_make_goal(status="suggested"))

        resp = client.get("/overview")

        assert resp.status_code == 200
        assert resp.json()["has_goals"] is False

    def test_has_goals_false_when_only_dismissed_goals(self, client):
        """has_goals is False when only dismissed goals exist."""
        save_goal(_make_goal(status="dismissed"))

        resp = client.get("/overview")

        assert resp.status_code == 200
        assert resp.json()["has_goals"] is False

    def test_has_goals_true_with_multiple_active_goals(self, client):
        """has_goals is True when multiple active goals exist."""
        save_goal(_make_goal(status="active", template="emergency"))
        save_goal(_make_goal(status="active", template="retirement"))

        resp = client.get("/overview")

        assert resp.status_code == 200
        assert resp.json()["has_goals"] is True

    def test_has_goals_true_when_active_and_suggested_goals_coexist(self, client):
        """has_goals is True when both active and suggested goals exist."""
        save_goal(_make_goal(status="active", template="emergency"))
        save_goal(_make_goal(status="suggested", template="retirement"))

        resp = client.get("/overview")

        assert resp.status_code == 200
        assert resp.json()["has_goals"] is True


# ---------------------------------------------------------------------------
# suggested_goals field
# ---------------------------------------------------------------------------

class TestSuggestedGoalsField:
    """Tests for suggested_goals in /overview response (Requirement 7.1)."""

    def test_suggested_goals_empty_when_no_goals(self, client):
        """suggested_goals is an empty list when no goals exist."""
        resp = client.get("/overview")

        assert resp.status_code == 200
        assert resp.json()["suggested_goals"] == []

    def test_suggested_goals_contains_only_suggested_status(self, client):
        """suggested_goals only includes goals with status='suggested'."""
        save_goal(_make_goal(status="suggested", template="emergency"))

        resp = client.get("/overview")

        assert resp.status_code == 200
        data = resp.json()
        assert len(data["suggested_goals"]) == 1
        assert data["suggested_goals"][0]["template"] == "emergency"

    def test_suggested_goals_excludes_active_goals(self, client):
        """Active goals do not appear in suggested_goals."""
        save_goal(_make_goal(status="active", template="emergency"))

        resp = client.get("/overview")

        assert resp.status_code == 200
        assert resp.json()["suggested_goals"] == []

    def test_suggested_goals_excludes_dismissed_goals(self, client):
        """Dismissed goals do not appear in suggested_goals."""
        save_goal(_make_goal(status="dismissed", template="emergency"))

        resp = client.get("/overview")

        assert resp.status_code == 200
        assert resp.json()["suggested_goals"] == []

    def test_suggested_goals_filters_correctly_with_mixed_statuses(self, client):
        """Only suggested goals appear when active, suggested, and dismissed all exist."""
        save_goal(_make_goal(status="active", template="emergency"))
        save_goal(_make_goal(status="suggested", template="retirement"))
        save_goal(_make_goal(status="dismissed", template="house"))

        resp = client.get("/overview")

        assert resp.status_code == 200
        data = resp.json()
        suggested = data["suggested_goals"]
        assert len(suggested) == 1
        assert suggested[0]["template"] == "retirement"

    def test_suggested_goals_includes_required_fields(self, client):
        """Each suggested goal card has id, name, template, target_amount, target_date, why."""
        goal = _make_goal(status="suggested", template="emergency",
                          name="Emergency Fund", target_amount=240_000,
                          description="6 months of expenses")
        save_goal(goal)

        resp = client.get("/overview")

        assert resp.status_code == 200
        cards = resp.json()["suggested_goals"]
        assert len(cards) == 1
        card = cards[0]
        assert "id" in card
        assert card["name"] == "Emergency Fund"
        assert card["template"] == "emergency"
        assert card["target_amount"] == 240_000
        assert "target_date" in card
        assert "why" in card

    def test_suggested_goals_returns_all_suggested_goals(self, client):
        """All suggested goals are returned, not just the first one."""
        save_goal(_make_goal(status="suggested", template="emergency"))
        save_goal(_make_goal(status="suggested", template="retirement"))
        save_goal(_make_goal(status="suggested", template="house"))

        resp = client.get("/overview")

        assert resp.status_code == 200
        assert len(resp.json()["suggested_goals"]) == 3
