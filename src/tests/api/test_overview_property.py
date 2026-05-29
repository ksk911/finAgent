"""Property-based tests for /overview flag consistency.

**Validates: Requirements 7.1**

Property 3: Flag Consistency
    The boolean flags in the overview response are always consistent with the
    data sections they describe:
      - has_holdings=False  → net_worth.mf_value == 0
      - has_income=False    → cash_flow is None or cash_flow.monthly_income == 0
      - has_goals=False     → goals array contains no active goals
      - has_profile=False   → profile-dependent data (user_name) is empty/null

Requirement 7.1:
    THE /overview API response SHALL return all available data sections
    (net_worth, cash_flow, goals, nudges, data_gaps, suggested_goals) along
    with boolean flags (has_holdings, has_profile, has_income, has_goals).
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta

from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from finagent.api.overview import _net_worth, _cash_flow, _goal_summaries
from finagent.models.goal import Goal
from finagent.models.mf import MFHolding
from finagent.models.profile import UserProfile
from finagent.storage import (
    get_or_create_user,
    save_goal,
    load_goals,
    delete_goal,
    save_assets,
    clear_mf_assets,
    clear_goals,
    clear_assets,
    reconcile_and_save,
)
from finagent.storage.goal_ops import load_goals as _load_goals


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fresh_user() -> int:
    """Create a unique isolated user for each hypothesis example."""
    uid = str(uuid.uuid4())[:12]
    return get_or_create_user(
        f"pbt-flag-{uid}",
        f"pbt-flag-{uid}@test.com",
        "PBT Flag User",
    )


def _cleanup(user_id: int) -> None:
    """Remove all test data for the given user."""
    clear_mf_assets(user_id)
    clear_goals(user_id)
    clear_assets(user_id)


def _make_holding(current_value: float) -> MFHolding:
    """Build a minimal MFHolding with the given current_value."""
    return MFHolding(
        scheme_name="Test Fund",
        folio="123/Test",
        amc="Test AMC",
        current_value=current_value,
        invested_value=current_value * 0.9,
        units=100.0,
        nav=current_value / 100.0,
    )


def _make_active_goal(user_id: int) -> Goal:
    """Build a minimal active Goal for the given user."""
    return Goal(
        user_id=user_id,
        name="Test Goal",
        template="emergency",
        target_amount=100_000,
        target_date=(date.today() + timedelta(days=365)).isoformat(),
        status="active",
    )


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

def _holding_value_strategy() -> st.SearchStrategy[float]:
    """Positive current_value for an MF holding."""
    return st.floats(min_value=1.0, max_value=10_000_000.0, allow_nan=False, allow_infinity=False)


def _income_strategy() -> st.SearchStrategy[float]:
    """Positive monthly income."""
    return st.floats(min_value=1.0, max_value=1_000_000.0, allow_nan=False, allow_infinity=False)


def _expenses_strategy() -> st.SearchStrategy[float]:
    """Non-negative monthly expenses."""
    return st.floats(min_value=0.0, max_value=500_000.0, allow_nan=False, allow_infinity=False)


# ---------------------------------------------------------------------------
# Property 3a: has_holdings=False → net_worth.mf_value == 0
# ---------------------------------------------------------------------------

@given(
    income=_income_strategy(),
    expenses=_expenses_strategy(),
)
@settings(
    max_examples=40,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_no_holdings_implies_zero_mf_value(income: float, expenses: float) -> None:
    """When has_holdings is False, net_worth.mf_value must be 0.

    **Validates: Requirements 7.1**

    The flag has_holdings reflects whether the user has any MF holdings.
    When it is False (no holdings stored), the mf_value in net_worth must
    be exactly 0 — there is nothing to sum.
    """
    user_id = _fresh_user()
    try:
        # No holdings stored — has_holdings will be False
        holdings: list[MFHolding] = []

        profile = UserProfile(
            user_id=user_id,
            monthly_income=income,
            total_monthly_expenses=expenses,
        )

        nw = _net_worth(user_id, holdings, profile)
        has_holdings = len(holdings) > 0

        assert not has_holdings, "Pre-condition: holdings list must be empty"
        assert nw["mf_value"] == 0.0, (
            f"has_holdings=False but net_worth.mf_value={nw['mf_value']} != 0. "
            f"Requirement 7.1 violated: flag must be consistent with data."
        )
    finally:
        _cleanup(user_id)


@given(current_value=_holding_value_strategy())
@settings(
    max_examples=40,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_with_holdings_implies_nonzero_mf_value(current_value: float) -> None:
    """When has_holdings is True, net_worth.mf_value must be > 0.

    **Validates: Requirements 7.1**

    The complement: when holdings exist, mf_value must reflect them.
    """
    user_id = _fresh_user()
    try:
        holdings = [_make_holding(current_value)]
        has_holdings = len(holdings) > 0

        nw = _net_worth(user_id, holdings, None)

        assert has_holdings, "Pre-condition: holdings list must be non-empty"
        assert nw["mf_value"] > 0.0, (
            f"has_holdings=True but net_worth.mf_value={nw['mf_value']} == 0. "
            f"Requirement 7.1 violated: flag must be consistent with data."
        )
        assert nw["mf_value"] == round(current_value, 2), (
            f"net_worth.mf_value={nw['mf_value']} does not match "
            f"holding current_value={current_value}."
        )
    finally:
        _cleanup(user_id)


# ---------------------------------------------------------------------------
# Property 3b: has_income=False → cash_flow is None or shows no income
# ---------------------------------------------------------------------------

@given(expenses=_expenses_strategy())
@settings(
    max_examples=40,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_no_income_implies_null_cash_flow(expenses: float) -> None:
    """When has_income is False, cash_flow must be None.

    **Validates: Requirements 7.1**

    has_income = profile is not None and profile.monthly_income > 0.
    When monthly_income == 0 (or profile is None), _cash_flow returns None,
    so the flag and the data section are consistent.
    """
    user_id = _fresh_user()
    try:
        # Case 1: no profile at all
        cash_no_profile = _cash_flow(None)
        has_income_no_profile = False  # profile is None → has_income=False

        assert cash_no_profile is None, (
            f"has_income=False (no profile) but cash_flow={cash_no_profile} is not None. "
            f"Requirement 7.1 violated."
        )

        # Case 2: profile with monthly_income == 0
        profile_zero_income = UserProfile(
            user_id=user_id,
            monthly_income=0,
            total_monthly_expenses=expenses,
        )
        cash_zero_income = _cash_flow(profile_zero_income)
        has_income_zero = profile_zero_income.monthly_income > 0  # False

        assert not has_income_zero, "Pre-condition: monthly_income must be 0"
        assert cash_zero_income is None, (
            f"has_income=False (income=0) but cash_flow={cash_zero_income} is not None. "
            f"Requirement 7.1 violated."
        )
    finally:
        _cleanup(user_id)


@given(
    income=_income_strategy(),
    expenses=_expenses_strategy(),
)
@settings(
    max_examples=40,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_with_income_implies_nonnull_cash_flow(income: float, expenses: float) -> None:
    """When has_income is True, cash_flow must not be None and must show income.

    **Validates: Requirements 7.1**
    """
    user_id = _fresh_user()
    try:
        profile = UserProfile(
            user_id=user_id,
            monthly_income=income,
            total_monthly_expenses=expenses,
        )
        cash = _cash_flow(profile)
        has_income = profile.monthly_income > 0  # True (income >= 1.0 from strategy)

        assert has_income, "Pre-condition: monthly_income must be > 0"
        assert cash is not None, (
            f"has_income=True but cash_flow is None. "
            f"Requirement 7.1 violated: flag must be consistent with data."
        )
        assert cash["income"] == round(income), (
            f"cash_flow.income={cash['income']} does not match "
            f"profile.monthly_income={income}."
        )
    finally:
        _cleanup(user_id)


# ---------------------------------------------------------------------------
# Property 3c: has_goals=False → goals array contains no active goals
# ---------------------------------------------------------------------------

@given(
    num_suggested=st.integers(min_value=0, max_value=3),
    num_dismissed=st.integers(min_value=0, max_value=3),
)
@settings(
    max_examples=40,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_no_active_goals_implies_empty_goals_array(
    num_suggested: int,
    num_dismissed: int,
) -> None:
    """When has_goals is False, the goals array in the response must be empty.

    **Validates: Requirements 7.1**

    has_goals = len(active_goals) > 0.
    When there are no active goals (only suggested/dismissed), the goals
    section must be empty — non-active goals must not appear there.
    """
    user_id = _fresh_user()
    try:
        # Store only suggested and dismissed goals — no active ones
        for i in range(num_suggested):
            g = Goal(
                user_id=user_id,
                name=f"Suggested Goal {i}",
                template="emergency",
                target_amount=50_000,
                target_date=(date.today() + timedelta(days=365)).isoformat(),
                status="suggested",
            )
            save_goal(g)

        for i in range(num_dismissed):
            g = Goal(
                user_id=user_id,
                name=f"Dismissed Goal {i}",
                template="retirement",
                target_amount=1_000_000,
                target_date=(date.today() + timedelta(days=3650)).isoformat(),
                status="dismissed",
            )
            save_goal(g)

        all_goals = _load_goals(user_id)
        active_goals = [g for g in all_goals if g.status == "active"]
        has_goals = len(active_goals) > 0

        # _goal_summaries only returns active goals
        goal_cards = _goal_summaries(user_id, [])

        assert not has_goals, (
            f"Pre-condition failed: expected no active goals, "
            f"found {len(active_goals)}"
        )
        assert goal_cards == [], (
            f"has_goals=False but goals array={goal_cards} is not empty. "
            f"Requirement 7.1 violated: non-active goals must not appear in goals section."
        )
    finally:
        _cleanup(user_id)


@given(num_active=st.integers(min_value=1, max_value=5))
@settings(
    max_examples=30,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_with_active_goals_implies_nonempty_goals_array(num_active: int) -> None:
    """When has_goals is True, the goals array must be non-empty.

    **Validates: Requirements 7.1**
    """
    user_id = _fresh_user()
    try:
        for i in range(num_active):
            g = Goal(
                user_id=user_id,
                name=f"Active Goal {i}",
                template="emergency",
                target_amount=100_000,
                target_date=(date.today() + timedelta(days=365)).isoformat(),
                status="active",
            )
            save_goal(g)

        all_goals = _load_goals(user_id)
        active_goals = [g for g in all_goals if g.status == "active"]
        has_goals = len(active_goals) > 0

        goal_cards = _goal_summaries(user_id, [])

        assert has_goals, "Pre-condition: must have at least one active goal"
        assert len(goal_cards) > 0, (
            f"has_goals=True but goals array is empty. "
            f"Requirement 7.1 violated: active goals must appear in goals section."
        )
    finally:
        _cleanup(user_id)


# ---------------------------------------------------------------------------
# Property 3d: has_profile=False → profile-dependent data is empty/null
# ---------------------------------------------------------------------------

@given(
    num_holdings=st.integers(min_value=0, max_value=3),
    holding_value=_holding_value_strategy(),
)
@settings(
    max_examples=30,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_no_profile_implies_null_cash_flow_and_no_user_name(
    num_holdings: int,
    holding_value: float,
) -> None:
    """When has_profile is False, profile-dependent data must be absent.

    **Validates: Requirements 7.1**

    has_profile = profile is not None and profile.onboarding_complete.
    When profile is None or onboarding is incomplete:
      - cash_flow must be None (requires monthly_income from profile)
      - user_name must be None or empty (requires profile.name)
    """
    user_id = _fresh_user()
    try:
        # Case 1: no profile at all
        holdings = [_make_holding(holding_value) for _ in range(num_holdings)]
        cash_no_profile = _cash_flow(None)
        has_profile_none = False  # profile is None

        assert not has_profile_none
        assert cash_no_profile is None, (
            f"has_profile=False (no profile) but cash_flow={cash_no_profile} is not None. "
            f"Requirement 7.1 violated."
        )

        # Case 2: profile exists but onboarding not complete
        incomplete_profile = UserProfile(
            user_id=user_id,
            monthly_income=50_000,
            onboarding_complete=False,
        )
        has_profile_incomplete = (
            incomplete_profile is not None and incomplete_profile.onboarding_complete
        )
        # user_name should be empty/None when profile is not complete
        user_name = incomplete_profile.name if incomplete_profile else None

        assert not has_profile_incomplete, (
            "Pre-condition: onboarding_complete must be False"
        )
        # user_name is empty string (default) when name not set
        assert not user_name, (
            f"has_profile=False (incomplete) but user_name='{user_name}' is not empty. "
            f"Requirement 7.1 violated."
        )
    finally:
        _cleanup(user_id)


@given(
    income=_income_strategy(),
    expenses=_expenses_strategy(),
    name=st.text(
        alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd")),
        min_size=1,
        max_size=50,
    ),
)
@settings(
    max_examples=30,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_complete_profile_implies_cash_flow_and_user_name(
    income: float,
    expenses: float,
    name: str,
) -> None:
    """When has_profile is True, cash_flow and user_name must be populated.

    **Validates: Requirements 7.1**
    """
    user_id = _fresh_user()
    try:
        profile = UserProfile(
            user_id=user_id,
            name=name,
            monthly_income=income,
            total_monthly_expenses=expenses,
            onboarding_complete=True,
        )
        has_profile = profile is not None and profile.onboarding_complete
        has_income = profile.monthly_income > 0

        cash = _cash_flow(profile)
        user_name = profile.name if profile else None

        assert has_profile, "Pre-condition: onboarding_complete must be True"

        # user_name must be populated when profile has a name
        assert user_name == name, (
            f"has_profile=True but user_name='{user_name}' != '{name}'. "
            f"Requirement 7.1 violated."
        )

        # cash_flow must be non-None when has_income is True
        if has_income:
            assert cash is not None, (
                f"has_profile=True and has_income=True but cash_flow is None. "
                f"Requirement 7.1 violated."
            )
    finally:
        _cleanup(user_id)
