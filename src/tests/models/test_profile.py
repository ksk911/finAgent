"""Tests for UserProfile storage (P1 + P2)."""

from finagent.models.profile import UserProfile
from finagent.storage import (
    save_profile, load_profile, update_profile,
    get_or_create_user,
)


def _test_user() -> int:
    return get_or_create_user("test-profile-user", "test@test.com", "Test User")


class TestUserProfile:
    def test_create_and_load(self):
        uid = _test_user()
        p = UserProfile(user_id=uid, monthly_income=110000, occupation="engineer")
        save_profile(p)
        loaded = load_profile(uid)
        assert loaded is not None
        assert loaded.monthly_income == 110000
        assert loaded.occupation == "engineer"

    def test_update_partial(self):
        uid = _test_user()
        save_profile(UserProfile(user_id=uid, monthly_income=100000))
        updated = update_profile(uid, {"occupation": "manager"})
        assert updated.monthly_income == 100000  # preserved
        assert updated.occupation == "manager"  # updated

    def test_onboarding_complete(self):
        uid = _test_user()
        p = UserProfile(user_id=uid, onboarding_complete=True)
        save_profile(p)
        loaded = load_profile(uid)
        assert loaded.onboarding_complete is True

    def test_savings_rate(self):
        p = UserProfile(user_id=1, monthly_income=100000, monthly_expenses=60000)
        assert p.savings_rate == 0.4

    def test_savings_rate_no_income(self):
        p = UserProfile(user_id=1)
        assert p.savings_rate is None

    def test_loans_and_emi(self):
        p = UserProfile(user_id=1, loans=[
            {"type": "home", "emi": 35000},
            {"type": "car", "emi": 12000},
        ])
        assert len(p.loans) == 2
        assert p.total_emi == 47000

    def test_load_nonexistent(self):
        assert load_profile(999999) is None

    def test_update_creates_if_missing(self):
        uid = get_or_create_user("test-update-create", "u@t.com", "U")
        profile = update_profile(uid, {"monthly_income": 50000})
        assert profile.monthly_income == 50000
