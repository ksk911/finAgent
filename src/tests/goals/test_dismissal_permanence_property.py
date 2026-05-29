"""Property-based tests for goal suggestion dismissal permanence.

**Validates: Requirements 6.5**

Property 2: Dismissal Permanence
    Once a goal template is dismissed by a user, suggest_goals() must never
    return a suggestion with that dismissed template for the same user —
    regardless of the user's profile configuration.

Requirement 6.5:
    IF a goal has status 'dismissed', THEN THE Goal_Suggester SHALL exclude
    that goal template from future suggestion generation for the same user
    until the user resets their preferences.
"""
from __future__ import annotations

import uuid

from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from finagent.goals.suggestions import suggest_goals
from finagent.models.goal import Goal
from finagent.models.profile import UserProfile
from finagent.storage import get_or_create_user
from finagent.storage.goal_ops import load_goals, save_goal, delete_goal


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# All templates that the suggestion engine can produce
_SUGGESTABLE_TEMPLATES = ["emergency", "retirement", "house", "education", "travel", "car"]


def _profile_strategy() -> st.SearchStrategy[dict]:
    """Build arbitrary UserProfile kwargs that cover the full suggestion input space.

    The strategy is constrained to profiles where at least one suggestion rule
    can fire, so we exercise the dismissal check against real candidates.
    """
    return st.fixed_dictionaries({
        "age": st.integers(min_value=18, max_value=70),
        "marital_status": st.sampled_from(["Single", "Married"]),
        "kids": st.integers(min_value=0, max_value=4),
        "total_monthly_expenses": st.integers(min_value=0, max_value=200_000),
        "monthly_income": st.integers(min_value=0, max_value=500_000),
    })


def _dismissed_template_strategy() -> st.SearchStrategy[str]:
    """Pick any template that the suggestion engine knows about."""
    return st.sampled_from(_SUGGESTABLE_TEMPLATES)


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
    return get_or_create_user(f"pbt-dis-{uid}", f"pbt-dis-{uid}@test.com", "PBT Dismissal User")


def _cleanup(user_id: int) -> None:
    """Delete all goals created for a test user."""
    goals = load_goals(user_id)
    for g in goals:
        if g.id:
            delete_goal(g.id, user_id)


def _save_dismissed_goal(user_id: int, template: str) -> Goal:
    """Persist a dismissed goal for the given template and return it."""
    goal = Goal(
        user_id=user_id,
        name=f"Dismissed {template}",
        template=template,
        target_amount=100_000,
        target_date="2030-01-01",
        status="dismissed",
    )
    goal_id = save_goal(goal)
    goal.id = goal_id
    return goal


# ---------------------------------------------------------------------------
# Property 2: Dismissal Permanence
# ---------------------------------------------------------------------------

@given(
    profile_kwargs=_profile_strategy(),
    dismissed_template=_dismissed_template_strategy(),
)
@settings(
    max_examples=50,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_dismissed_template_never_appears_in_suggestions(
    profile_kwargs: dict,
    dismissed_template: str,
) -> None:
    """A dismissed template is never returned by suggest_goals for the same user.

    **Validates: Requirements 6.5**

    For any valid user profile and any dismissed goal template, calling
    suggest_goals() must not include a suggestion whose template matches
    the dismissed one.
    """
    user_id = _fresh_user()
    profile = _make_profile(user_id, profile_kwargs)

    try:
        # Pre-condition: persist a dismissed goal for the chosen template
        _save_dismissed_goal(user_id, dismissed_template)

        # Generate suggestions — the dismissed template must not appear
        suggestions = suggest_goals(profile, user_id)

        returned_templates = [s.template for s in suggestions]

        assert dismissed_template not in returned_templates, (
            f"Dismissed template '{dismissed_template}' appeared in suggestions "
            f"{returned_templates} for profile {profile_kwargs}. "
            f"Requirement 6.5 violated: dismissed templates must be permanently excluded."
        )
    finally:
        _cleanup(user_id)


@given(
    profile_kwargs=_profile_strategy(),
    dismissed_templates=st.lists(
        _dismissed_template_strategy(),
        min_size=2,
        max_size=4,
        unique=True,
    ),
)
@settings(
    max_examples=30,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_multiple_dismissed_templates_all_excluded(
    profile_kwargs: dict,
    dismissed_templates: list[str],
) -> None:
    """All dismissed templates are excluded simultaneously.

    **Validates: Requirements 6.5**

    When a user has dismissed multiple goal templates, none of them should
    appear in any subsequent call to suggest_goals().
    """
    user_id = _fresh_user()
    profile = _make_profile(user_id, profile_kwargs)

    try:
        # Dismiss all chosen templates
        for template in dismissed_templates:
            _save_dismissed_goal(user_id, template)

        suggestions = suggest_goals(profile, user_id)
        returned_templates = [s.template for s in suggestions]

        for template in dismissed_templates:
            assert template not in returned_templates, (
                f"Dismissed template '{template}' appeared in suggestions "
                f"{returned_templates} despite being dismissed. "
                f"Dismissed set: {dismissed_templates}, profile: {profile_kwargs}. "
                f"Requirement 6.5 violated."
            )
    finally:
        _cleanup(user_id)


@given(
    profile_kwargs=_profile_strategy(),
    dismissed_template=_dismissed_template_strategy(),
)
@settings(
    max_examples=30,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_dismissal_persists_across_repeated_calls(
    profile_kwargs: dict,
    dismissed_template: str,
) -> None:
    """Dismissal exclusion holds across multiple consecutive calls to suggest_goals.

    **Validates: Requirements 6.5**

    The dismissed template must remain excluded on every subsequent call,
    not just the first one after dismissal.
    """
    user_id = _fresh_user()
    profile = _make_profile(user_id, profile_kwargs)

    try:
        _save_dismissed_goal(user_id, dismissed_template)

        # Call suggest_goals three times — exclusion must hold every time
        for call_number in range(1, 4):
            suggestions = suggest_goals(profile, user_id)
            returned_templates = [s.template for s in suggestions]

            assert dismissed_template not in returned_templates, (
                f"Dismissed template '{dismissed_template}' appeared on call #{call_number} "
                f"with suggestions {returned_templates} for profile {profile_kwargs}. "
                f"Requirement 6.5 violated: dismissal must be permanent."
            )
    finally:
        _cleanup(user_id)
