"""Unit tests for goal suggestion logic.

Covers:
- Suggestion generation with various profile configurations
- Idempotency (calling twice returns same suggestions without duplicates)
- Dismissed template exclusion
- Atomic rollback on storage failure

Requirements: 5.1, 5.7, 5.8
"""
from __future__ import annotations

from datetime import date
from unittest.mock import patch, MagicMock

import pytest
from dateutil.relativedelta import relativedelta

from finagent.goals.suggestions import (
    suggest_goals,
    generate_and_store_suggestions,
    _has_dismissed,
)
from finagent.models.goal import Goal
from finagent.models.profile import UserProfile
from finagent.storage import get_or_create_user
from finagent.storage.goal_ops import load_goals, save_goal


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _uid(tag: str = "suggestions") -> int:
    return get_or_create_user(f"test-{tag}", f"{tag}@test.com", "Test User")


def _profile(**kwargs) -> UserProfile:
    """Build a UserProfile with sensible defaults, overridable via kwargs."""
    defaults = dict(
        user_id=1,
        age=30,
        marital_status="Single",
        kids=0,
        total_monthly_expenses=0,
        monthly_expenses=0,
    )
    defaults.update(kwargs)
    return UserProfile(**defaults)


# ---------------------------------------------------------------------------
# suggest_goals — profile-based generation (Req 5.1, 5.8)
# ---------------------------------------------------------------------------

class TestSuggestGoalsMarriedWithExpenses:
    """Married user with expenses → emergency + retirement + house (Req 5.1, 5.2, 5.3, 5.4)."""

    def test_generates_three_suggestions(self):
        uid = _uid("married-exp")
        profile = _profile(user_id=uid, age=35, marital_status="Married",
                           total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        assert len(suggestions) == 3

    def test_first_suggestion_is_emergency(self):
        uid = _uid("married-emg")
        profile = _profile(user_id=uid, age=35, marital_status="Married",
                           total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        assert suggestions[0].template == "emergency"

    def test_emergency_target_amount_is_six_months(self):
        uid = _uid("married-emg-amt")
        monthly = 40_000
        profile = _profile(user_id=uid, age=35, marital_status="Married",
                           total_monthly_expenses=monthly)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        emergency = next(s for s in suggestions if s.template == "emergency")
        assert emergency.target_amount == 6 * monthly

    def test_emergency_target_date_is_twelve_months_out(self):
        uid = _uid("married-emg-date")
        profile = _profile(user_id=uid, age=35, marital_status="Married",
                           total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        emergency = next(s for s in suggestions if s.template == "emergency")
        expected = (date.today() + relativedelta(months=12)).isoformat()
        assert emergency.target_date == expected

    def test_second_suggestion_is_retirement(self):
        uid = _uid("married-ret")
        profile = _profile(user_id=uid, age=35, marital_status="Married",
                           total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        assert suggestions[1].template == "retirement"

    def test_retirement_target_amount_is_25x_annual(self):
        uid = _uid("married-ret-amt")
        monthly = 40_000
        profile = _profile(user_id=uid, age=35, marital_status="Married",
                           total_monthly_expenses=monthly)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        retirement = next(s for s in suggestions if s.template == "retirement")
        assert retirement.target_amount == 25 * monthly * 12

    def test_retirement_target_date_is_age_60(self):
        uid = _uid("married-ret-date")
        age = 35
        profile = _profile(user_id=uid, age=age, marital_status="Married",
                           total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        retirement = next(s for s in suggestions if s.template == "retirement")
        expected_year = date.today().year + (60 - age)
        assert retirement.target_date.startswith(str(expected_year))

    def test_third_suggestion_is_house(self):
        uid = _uid("married-house")
        profile = _profile(user_id=uid, age=35, marital_status="Married",
                           total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        assert suggestions[2].template == "house"

    def test_house_target_amount_is_20_percent_of_template(self):
        uid = _uid("married-house-amt")
        profile = _profile(user_id=uid, age=35, marital_status="Married",
                           total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        house = next(s for s in suggestions if s.template == "house")
        # Template default is ₹10L; 20% = ₹2L
        assert house.target_amount == 10_00_000 * 0.20

    def test_house_target_date_is_five_years_out(self):
        uid = _uid("married-house-date")
        profile = _profile(user_id=uid, age=35, marital_status="Married",
                           total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        house = next(s for s in suggestions if s.template == "house")
        expected = (date.today() + relativedelta(years=5)).isoformat()
        assert house.target_date == expected

    def test_all_suggestions_have_status_suggested(self):
        uid = _uid("married-status")
        profile = _profile(user_id=uid, age=35, marital_status="Married",
                           total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        assert all(s.status == "suggested" for s in suggestions)

    def test_no_house_when_user_has_real_estate(self):
        uid = _uid("married-realestate")
        profile = _profile(user_id=uid, age=35, marital_status="Married",
                           total_monthly_expenses=50_000)
        real_estate_asset = [{"asset_type": "realestate", "current_value": 5_000_000}]
        with patch("finagent.goals.suggestions.load_assets", return_value=real_estate_asset):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "house" not in templates


class TestSuggestGoalsSingleUnder35WithExpenses:
    """Single user under 35 with expenses → emergency + retirement + travel/car (Req 5.1, 5.6)."""

    def test_generates_three_suggestions(self):
        uid = _uid("single-exp")
        profile = _profile(user_id=uid, age=28, marital_status="Single",
                           total_monthly_expenses=30_000)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        assert len(suggestions) == 3

    def test_includes_emergency_and_retirement(self):
        uid = _uid("single-emg-ret")
        profile = _profile(user_id=uid, age=28, marital_status="Single",
                           total_monthly_expenses=30_000)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "emergency" in templates
        assert "retirement" in templates

    def test_third_suggestion_is_travel_when_no_car_goal(self):
        uid = _uid("single-travel")
        profile = _profile(user_id=uid, age=28, marital_status="Single",
                           total_monthly_expenses=30_000)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "travel" in templates

    def test_travel_target_date_is_two_years_out(self):
        uid = _uid("single-travel-date")
        profile = _profile(user_id=uid, age=28, marital_status="Single",
                           total_monthly_expenses=30_000)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        travel = next(s for s in suggestions if s.template == "travel")
        expected = (date.today() + relativedelta(years=2)).isoformat()
        assert travel.target_date == expected

    def test_no_travel_car_when_age_35_or_older(self):
        uid = _uid("single-age35")
        profile = _profile(user_id=uid, age=35, marital_status="Single",
                           total_monthly_expenses=30_000)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "travel" not in templates
        assert "car" not in templates

    def test_no_travel_car_when_married(self):
        uid = _uid("married-no-travel")
        profile = _profile(user_id=uid, age=28, marital_status="Married",
                           total_monthly_expenses=30_000)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "travel" not in templates
        assert "car" not in templates


class TestSuggestGoalsWithKids:
    """User with kids → education suggestion (Req 5.5)."""

    def test_education_suggested_when_kids_present(self):
        uid = _uid("kids-edu")
        profile = _profile(user_id=uid, age=35, marital_status="Married",
                           kids=2, total_monthly_expenses=0)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "education" in templates

    def test_education_target_amount_scales_with_kids(self):
        uid = _uid("kids-edu-amt")
        kids = 3
        profile = _profile(user_id=uid, age=35, marital_status="Married",
                           kids=kids, total_monthly_expenses=0)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        education = next(s for s in suggestions if s.template == "education")
        assert education.target_amount == 25_00_000 * kids

    def test_education_target_date_is_18_years_out(self):
        uid = _uid("kids-edu-date")
        profile = _profile(user_id=uid, age=35, marital_status="Married",
                           kids=1, total_monthly_expenses=0)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        education = next(s for s in suggestions if s.template == "education")
        expected = (date.today() + relativedelta(years=18)).isoformat()
        assert education.target_date == expected

    def test_no_education_when_no_kids(self):
        uid = _uid("no-kids")
        profile = _profile(user_id=uid, age=35, marital_status="Married",
                           kids=0, total_monthly_expenses=0)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "education" not in templates


class TestSuggestGoalsNoExpenses:
    """User with no expenses → skip emergency and retirement (Req 5.8)."""

    def test_no_emergency_when_expenses_zero(self):
        uid = _uid("no-exp-emg")
        profile = _profile(user_id=uid, age=30, marital_status="Single",
                           total_monthly_expenses=0)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "emergency" not in templates

    def test_no_retirement_when_expenses_zero(self):
        uid = _uid("no-exp-ret")
        profile = _profile(user_id=uid, age=30, marital_status="Single",
                           total_monthly_expenses=0)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "retirement" not in templates

    def test_evaluates_criteria_4_through_6_when_no_expenses(self):
        """With no expenses, should still suggest house/education/travel/car."""
        uid = _uid("no-exp-house")
        profile = _profile(user_id=uid, age=28, marital_status="Married",
                           kids=1, total_monthly_expenses=0)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        # Should get house and education (married + kids, no expenses)
        assert "house" in templates
        assert "education" in templates

    def test_no_expenses_via_monthly_expenses_field(self):
        """monthly_expenses=0 also triggers the skip (Req 5.8)."""
        uid = _uid("no-exp-legacy")
        profile = _profile(user_id=uid, age=30, marital_status="Single",
                           total_monthly_expenses=0, monthly_expenses=0)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "emergency" not in templates
        assert "retirement" not in templates


class TestSuggestGoalsStopsAtThree:
    """Suggestion generation stops at 3 regardless of how many criteria match (Req 5.1)."""

    def test_max_three_suggestions_returned(self):
        uid = _uid("max-three")
        # Profile that matches all criteria: married, kids, expenses, age < 35
        profile = _profile(user_id=uid, age=28, marital_status="Married",
                           kids=2, total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        assert len(suggestions) <= 3

    def test_exactly_three_when_all_criteria_match(self):
        uid = _uid("exactly-three")
        profile = _profile(user_id=uid, age=28, marital_status="Married",
                           kids=2, total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_assets", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        assert len(suggestions) == 3

    def test_fewer_than_three_when_few_criteria_match(self):
        uid = _uid("few-criteria")
        # Only education matches (married, no expenses, 1 kid, age >= 35)
        profile = _profile(user_id=uid, age=40, marital_status="Single",
                           kids=1, total_monthly_expenses=0)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            with patch("finagent.goals.suggestions.load_assets", return_value=[]):
                suggestions = suggest_goals(profile, uid)
        assert len(suggestions) == 1
        assert suggestions[0].template == "education"


# ---------------------------------------------------------------------------
# Dismissed template exclusion (Req 6.5)
# ---------------------------------------------------------------------------

class TestDismissedTemplateExclusion:
    """Dismissed templates are not re-suggested (Req 6.5)."""

    def test_dismissed_emergency_not_re_suggested(self):
        uid = _uid("dismiss-emg")
        # Save a dismissed emergency goal
        save_goal(Goal(user_id=uid, name="Emergency Fund", template="emergency",
                       target_amount=300_000, target_date="2027-01-01",
                       status="dismissed"))
        profile = _profile(user_id=uid, age=30, marital_status="Single",
                           total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_goals", return_value=load_goals(uid)):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "emergency" not in templates

    def test_dismissed_retirement_not_re_suggested(self):
        uid = _uid("dismiss-ret")
        save_goal(Goal(user_id=uid, name="Retirement", template="retirement",
                       target_amount=10_000_000, target_date="2050-01-01",
                       status="dismissed"))
        profile = _profile(user_id=uid, age=30, marital_status="Single",
                           total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_goals", return_value=load_goals(uid)):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "retirement" not in templates

    def test_dismissed_house_not_re_suggested(self):
        uid = _uid("dismiss-house")
        save_goal(Goal(user_id=uid, name="House Down Payment", template="house",
                       target_amount=200_000, target_date="2030-01-01",
                       status="dismissed"))
        profile = _profile(user_id=uid, age=30, marital_status="Married",
                           total_monthly_expenses=0)
        with patch("finagent.goals.suggestions.load_goals", return_value=load_goals(uid)):
            with patch("finagent.goals.suggestions.load_assets", return_value=[]):
                suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "house" not in templates

    def test_has_dismissed_returns_true_for_dismissed_template(self):
        uid = _uid("has-dismissed-true")
        save_goal(Goal(user_id=uid, name="Emergency Fund", template="emergency",
                       target_amount=300_000, target_date="2027-01-01",
                       status="dismissed"))
        assert _has_dismissed(uid, "emergency") is True

    def test_has_dismissed_returns_false_for_active_template(self):
        uid = _uid("has-dismissed-false")
        save_goal(Goal(user_id=uid, name="Emergency Fund", template="emergency",
                       target_amount=300_000, target_date="2027-01-01",
                       status="active"))
        assert _has_dismissed(uid, "emergency") is False

    def test_has_dismissed_returns_false_when_no_goals(self):
        uid = _uid("has-dismissed-empty")
        assert _has_dismissed(uid, "emergency") is False

    def test_non_dismissed_templates_still_suggested(self):
        """Only the dismissed template is excluded; others still appear."""
        uid = _uid("dismiss-partial")
        save_goal(Goal(user_id=uid, name="Emergency Fund", template="emergency",
                       target_amount=300_000, target_date="2027-01-01",
                       status="dismissed"))
        profile = _profile(user_id=uid, age=30, marital_status="Single",
                           total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_goals", return_value=load_goals(uid)):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "emergency" not in templates
        assert "retirement" in templates


# ---------------------------------------------------------------------------
# generate_and_store_suggestions — idempotency (Req 5.7)
# ---------------------------------------------------------------------------

class TestIdempotency:
    """Calling generate_and_store_suggestions twice returns same suggestions (Req 5.7)."""

    def test_second_call_returns_existing_suggestions(self):
        uid = _uid("idempotent")
        profile = _profile(user_id=uid, age=30, marital_status="Single",
                           total_monthly_expenses=40_000)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            first_result = generate_and_store_suggestions(uid, profile)

        second_result = generate_and_store_suggestions(uid, profile)

        assert len(first_result) == len(second_result)

    def test_no_duplicate_goals_after_two_calls(self):
        uid = _uid("no-dup")
        profile = _profile(user_id=uid, age=30, marital_status="Single",
                           total_monthly_expenses=40_000)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            generate_and_store_suggestions(uid, profile)

        generate_and_store_suggestions(uid, profile)

        all_goals = load_goals(uid)
        suggested = [g for g in all_goals if g.status == "suggested"]
        templates = [g.template for g in suggested]
        # No template should appear more than once
        assert len(templates) == len(set(templates))

    def test_second_call_returns_same_goal_ids(self):
        uid = _uid("same-ids")
        profile = _profile(user_id=uid, age=30, marital_status="Single",
                           total_monthly_expenses=40_000)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            first_result = generate_and_store_suggestions(uid, profile)

        second_result = generate_and_store_suggestions(uid, profile)

        first_ids = sorted(g.id for g in first_result)
        second_ids = sorted(g.id for g in second_result)
        assert first_ids == second_ids

    def test_idempotent_with_no_suggestions(self):
        """If no criteria match, both calls return empty list."""
        uid = _uid("idempotent-empty")
        # Profile that matches nothing: age >= 55, no expenses, not married, no kids
        profile = _profile(user_id=uid, age=60, marital_status="Single",
                           kids=0, total_monthly_expenses=0)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            first_result = generate_and_store_suggestions(uid, profile)
        second_result = generate_and_store_suggestions(uid, profile)
        assert first_result == []
        assert second_result == []


# ---------------------------------------------------------------------------
# generate_and_store_suggestions — atomic rollback (Req 5.7)
# ---------------------------------------------------------------------------

class TestAtomicRollback:
    """If storage fails mid-way, no suggestions are persisted (Req 5.7)."""

    def test_rollback_on_first_save_failure(self):
        uid = _uid("rollback-first")
        profile = _profile(user_id=uid, age=30, marital_status="Single",
                           total_monthly_expenses=40_000)

        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            with patch("finagent.goals.suggestions.save_goal",
                       side_effect=Exception("DB write failed")):
                with pytest.raises(RuntimeError, match="Failed to store goal suggestions"):
                    generate_and_store_suggestions(uid, profile)

        # No goals should be persisted
        all_goals = load_goals(uid)
        assert all_goals == []

    def test_rollback_on_second_save_failure(self):
        """Failure on the 2nd save should roll back the 1st saved goal."""
        uid = _uid("rollback-second")
        profile = _profile(user_id=uid, age=30, marital_status="Single",
                           total_monthly_expenses=40_000)

        call_count = 0

        def _save_side_effect(goal: Goal) -> int:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                # First call succeeds — actually save to DB
                from finagent.storage.goal_ops import save_goal as real_save
                return real_save(goal)
            raise Exception("DB write failed on 2nd goal")

        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            with patch("finagent.goals.suggestions.save_goal",
                       side_effect=_save_side_effect):
                with pytest.raises(RuntimeError):
                    generate_and_store_suggestions(uid, profile)

        # The first goal that was saved should have been rolled back
        all_goals = load_goals(uid)
        suggested = [g for g in all_goals if g.status == "suggested"]
        assert suggested == []

    def test_raises_runtime_error_on_storage_failure(self):
        uid = _uid("rollback-raises")
        profile = _profile(user_id=uid, age=30, marital_status="Single",
                           total_monthly_expenses=40_000)

        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            with patch("finagent.goals.suggestions.save_goal",
                       side_effect=Exception("Storage unavailable")):
                with pytest.raises(RuntimeError):
                    generate_and_store_suggestions(uid, profile)

    def test_successful_storage_persists_all_goals(self):
        uid = _uid("store-success")
        profile = _profile(user_id=uid, age=30, marital_status="Single",
                           total_monthly_expenses=40_000)

        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            result = generate_and_store_suggestions(uid, profile)

        all_goals = load_goals(uid)
        suggested = [g for g in all_goals if g.status == "suggested"]
        assert len(suggested) == len(result)
        assert len(suggested) > 0


# ---------------------------------------------------------------------------
# Retirement age boundary (Req 5.3)
# ---------------------------------------------------------------------------

class TestRetirementAgeBoundary:
    """Retirement is only suggested when age < 55 (Req 5.3)."""

    def test_retirement_suggested_when_age_54(self):
        uid = _uid("age-54")
        profile = _profile(user_id=uid, age=54, marital_status="Single",
                           total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "retirement" in templates

    def test_retirement_not_suggested_when_age_55(self):
        uid = _uid("age-55")
        profile = _profile(user_id=uid, age=55, marital_status="Single",
                           total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "retirement" not in templates

    def test_retirement_not_suggested_when_age_60(self):
        uid = _uid("age-60")
        profile = _profile(user_id=uid, age=60, marital_status="Single",
                           total_monthly_expenses=50_000)
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            suggestions = suggest_goals(profile, uid)
        templates = [s.template for s in suggestions]
        assert "retirement" not in templates
