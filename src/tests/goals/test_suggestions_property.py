"""Property-based tests for goal suggestion idempotency.

**Validates: Requirements 5.7**

Property 1: Suggestion Idempotency
    Calling generate_and_store_suggestions(user_id, profile) multiple times for
    the same user always returns the same suggestions — no duplicates are created,
    and the same goal IDs are returned on subsequent calls.
"""
from __future__ import annotations

import uuid
from unittest.mock import patch

from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from finagent.goals.suggestions import generate_and_store_suggestions
from finagent.models.profile import UserProfile
from finagent.storage import get_or_create_user
from finagent.storage.goal_ops import load_goals, delete_goal


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

def _profile_strategy() -> st.SearchStrategy[dict]:
    """Build arbitrary UserProfile kwargs covering the relevant input space."""
    return st.fixed_dictionaries({
        "age": st.integers(min_value=18, max_value=70),
        "marital_status": st.sampled_from(["Single", "Married"]),
        "kids": st.integers(min_value=0, max_value=4),
        "total_monthly_expenses": st.integers(min_value=0, max_value=200_000),
        "monthly_income": st.integers(min_value=0, max_value=500_000),
    })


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
    return get_or_create_user(f"pbt-{uid}", f"pbt-{uid}@test.com", "PBT User")


def _cleanup(user_id: int) -> None:
    """Delete all goals created for a test user."""
    goals = load_goals(user_id)
    for g in goals:
        if g.id:
            delete_goal(g.id, user_id)


# ---------------------------------------------------------------------------
# Property 1: Suggestion Idempotency
# ---------------------------------------------------------------------------

@given(profile_kwargs=_profile_strategy())
@settings(
    max_examples=30,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_idempotency_same_count(profile_kwargs: dict) -> None:
    """Second call returns the same number of suggestions as the first call.

    **Validates: Requirements 5.7**
    """
    user_id = _fresh_user()
    profile = _make_profile(user_id, profile_kwargs)

    try:
        # First call — no existing goals, so suggestions are generated fresh.
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            first_result = generate_and_store_suggestions(user_id, profile)

        # Second call — uses real storage (existing suggested goals are returned).
        second_result = generate_and_store_suggestions(user_id, profile)

        assert len(first_result) == len(second_result), (
            f"First call returned {len(first_result)} suggestions, "
            f"second call returned {len(second_result)} for profile {profile_kwargs}"
        )
    finally:
        _cleanup(user_id)


@given(profile_kwargs=_profile_strategy())
@settings(
    max_examples=30,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_idempotency_same_goal_ids(profile_kwargs: dict) -> None:
    """Second call returns the exact same goal IDs as the first call.

    **Validates: Requirements 5.7**
    """
    user_id = _fresh_user()
    profile = _make_profile(user_id, profile_kwargs)

    try:
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            first_result = generate_and_store_suggestions(user_id, profile)

        second_result = generate_and_store_suggestions(user_id, profile)

        first_ids = sorted(g.id for g in first_result)
        second_ids = sorted(g.id for g in second_result)

        assert first_ids == second_ids, (
            f"Goal IDs changed between calls: first={first_ids}, second={second_ids} "
            f"for profile {profile_kwargs}"
        )
    finally:
        _cleanup(user_id)


@given(profile_kwargs=_profile_strategy())
@settings(
    max_examples=30,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_idempotency_no_duplicates_in_storage(profile_kwargs: dict) -> None:
    """After two calls, no goal template appears more than once in suggested goals.

    **Validates: Requirements 5.7**
    """
    user_id = _fresh_user()
    profile = _make_profile(user_id, profile_kwargs)

    try:
        with patch("finagent.goals.suggestions.load_goals", return_value=[]):
            generate_and_store_suggestions(user_id, profile)

        generate_and_store_suggestions(user_id, profile)

        all_goals = load_goals(user_id)
        suggested = [g for g in all_goals if g.status == "suggested"]
        templates = [g.template for g in suggested]

        assert len(templates) == len(set(templates)), (
            f"Duplicate templates found in storage after two calls: {templates} "
            f"for profile {profile_kwargs}"
        )
    finally:
        _cleanup(user_id)
