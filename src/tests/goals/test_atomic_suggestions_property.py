"""Property-based tests for atomic goal suggestion storage.

**Validates: Requirements 5.7**

Property 4: Atomic Suggestions
    Either all suggested goals are stored successfully, or none are.
    When the storage layer fails partway through (e.g., after saving some but
    not all goals), the entire suggestion process is rolled back — no partial
    state is left in the database.

Requirement 5.7:
    WHEN the Goal_Suggester generates suggestions, THE Goal_Suggester SHALL
    store each suggested goal with status "suggested" in the goals storage;
    IF the storage operation fails, THEN THE Goal_Suggester SHALL roll back
    the entire suggestion process and treat it as a system error.
"""
from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest
from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from finagent.goals.suggestions import generate_and_store_suggestions
from finagent.models.goal import Goal
from finagent.models.profile import UserProfile
from finagent.storage import get_or_create_user
from finagent.storage.goal_ops import load_goals, save_goal, delete_goal


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

def _profile_strategy() -> st.SearchStrategy[dict]:
    """Build arbitrary UserProfile kwargs that will produce at least one suggestion.

    Constrained so that at least one suggestion rule fires (expenses > 0 ensures
    emergency + retirement are candidates), giving the atomicity property
    something meaningful to verify.
    """
    return st.fixed_dictionaries({
        "age": st.integers(min_value=18, max_value=54),
        "marital_status": st.sampled_from(["Single", "Married"]),
        "kids": st.integers(min_value=0, max_value=4),
        # Ensure expenses > 0 so at least emergency + retirement fire
        "total_monthly_expenses": st.integers(min_value=1_000, max_value=200_000),
        "monthly_income": st.integers(min_value=0, max_value=500_000),
    })


def _fail_after_n_strategy() -> st.SearchStrategy[int]:
    """Generate N in [1, 2] — fail after the 1st or 2nd successful save.

    With expenses > 0 and age < 55, at least 2 suggestions are generated
    (emergency + retirement), so failing after 1 always exercises partial-save
    rollback.
    """
    return st.integers(min_value=1, max_value=2)


def _make_profile(user_id: int, kwargs: dict) -> UserProfile:
    return UserProfile(
        user_id=user_id,
        age=kwargs["age"],
        marital_status=kwargs["marital_status"],
        kids=kwargs["kids"],
        total_monthly_expenses=kwargs["total_monthly_expenses"],
        monthly_income=kwargs["monthly_income"],
    )


def _fresh_user() -> int:
    """Create a unique user for each hypothesis example to avoid state leakage."""
    uid = str(uuid.uuid4())[:12]
    return get_or_create_user(f"pbt-atom-{uid}", f"pbt-atom-{uid}@test.com", "PBT Atomic User")


def _cleanup(user_id: int) -> None:
    """Delete all goals created for a test user."""
    goals = load_goals(user_id)
    for g in goals:
        if g.id:
            delete_goal(g.id, user_id)


def _make_fail_after_n_side_effect(n: int):
    """Return a save_goal side-effect that succeeds for the first n-1 calls,
    then raises on the nth call, simulating a mid-batch storage failure.
    """
    from finagent.storage.goal_ops import save_goal as real_save

    call_count = 0

    def _side_effect(goal: Goal) -> int:
        nonlocal call_count
        call_count += 1
        if call_count < n:
            # Succeed — actually persist to DB so rollback has something to undo
            return real_save(goal)
        raise Exception(f"Simulated DB failure on save #{call_count}")

    return _side_effect


# ---------------------------------------------------------------------------
# Property 4: Atomic Suggestions
# ---------------------------------------------------------------------------

@given(
    profile_kwargs=_profile_strategy(),
    fail_after=_fail_after_n_strategy(),
)
@settings(
    max_examples=40,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_atomic_no_partial_state_on_failure(
    profile_kwargs: dict,
    fail_after: int,
) -> None:
    """When storage fails mid-batch, no suggested goals remain in the database.

    **Validates: Requirements 5.7**

    For any valid profile and any failure point N (fail after saving N-1 goals),
    after the RuntimeError is raised the database must contain zero goals with
    status "suggested" for that user — the partial write is fully rolled back.
    """
    user_id = _fresh_user()
    profile = _make_profile(user_id, profile_kwargs)

    try:
        side_effect = _make_fail_after_n_side_effect(fail_after)

        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            with patch("finagent.goals.suggestions.save_goal", side_effect=side_effect):
                with pytest.raises(RuntimeError):
                    generate_and_store_suggestions(user_id, profile)

        # Post-condition: no suggested goals must exist (full rollback)
        all_goals = load_goals(user_id)
        suggested = [g for g in all_goals if g.status == "suggested"]

        assert suggested == [], (
            f"Partial state detected after storage failure: "
            f"{len(suggested)} suggested goal(s) remain in DB "
            f"(fail_after={fail_after}, profile={profile_kwargs}). "
            f"Requirement 5.7 violated: rollback must remove all partial writes."
        )
    finally:
        _cleanup(user_id)


@given(profile_kwargs=_profile_strategy())
@settings(
    max_examples=30,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_atomic_all_goals_stored_on_success(profile_kwargs: dict) -> None:
    """When storage succeeds, all generated suggestions are persisted.

    **Validates: Requirements 5.7**

    The complement of the rollback property: a successful run must store
    every suggestion that was generated — no silent partial writes.
    """
    user_id = _fresh_user()
    profile = _make_profile(user_id, profile_kwargs)

    try:
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            result = generate_and_store_suggestions(user_id, profile)

        all_goals = load_goals(user_id)
        suggested = [g for g in all_goals if g.status == "suggested"]

        assert len(suggested) == len(result), (
            f"Expected {len(result)} suggested goals in DB, "
            f"found {len(suggested)} (profile={profile_kwargs}). "
            f"Requirement 5.7 violated: all generated suggestions must be stored."
        )
    finally:
        _cleanup(user_id)


@given(profile_kwargs=_profile_strategy())
@settings(
    max_examples=30,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_atomic_first_save_failure_leaves_no_goals(profile_kwargs: dict) -> None:
    """Failure on the very first save leaves zero goals in the database.

    **Validates: Requirements 5.7**

    When the first save_goal call raises, there is nothing to roll back yet,
    but the function must still raise RuntimeError and leave the DB clean.
    """
    user_id = _fresh_user()
    profile = _make_profile(user_id, profile_kwargs)

    try:
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            with patch(
                "finagent.goals.suggestions.save_goal",
                side_effect=Exception("DB unavailable"),
            ):
                with pytest.raises(RuntimeError):
                    generate_and_store_suggestions(user_id, profile)

        all_goals = load_goals(user_id)
        suggested = [g for g in all_goals if g.status == "suggested"]

        assert suggested == [], (
            f"Suggested goals found after first-save failure: {suggested} "
            f"(profile={profile_kwargs}). "
            f"Requirement 5.7 violated: no goals should be stored when first save fails."
        )
    finally:
        _cleanup(user_id)
