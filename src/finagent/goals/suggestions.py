"""Goal suggestion engine — generates personalized goal recommendations post-onboarding.

Evaluates suggestion rules in priority order (emergency → retirement → house →
education → travel/car), stopping once 3 suggestions have been generated.
"""
import logging
from datetime import date, timedelta
from dateutil.relativedelta import relativedelta

from finagent.models.goal import Goal, GOAL_TEMPLATES
from finagent.models.profile import UserProfile
from finagent.storage.goal_ops import load_goals, save_goal
from finagent.storage.asset_ops import load_assets

log = logging.getLogger("finagent.goals")

# Template default amounts (in ₹) used when computed value is unavailable
_TEMPLATE_DEFAULTS = {
    "emergency": 300_000,
    "retirement": 10_000_000,
    "house": 10_00_000,       # ₹10L — target is 20% of this = ₹2L
    "education": 25_00_000,   # ₹25L per kid
    "travel": 2_00_000,
    "car": 10_00_000,
}


def suggest_goals(profile: UserProfile, user_id: int) -> list[Goal]:
    """Generate up to 3 goal suggestions from profile data.

    Evaluates rules in priority order, skipping dismissed templates and
    stopping once 3 suggestions are collected.

    Args:
        profile: The user's financial profile.
        user_id: The user's ID.

    Returns:
        List of Goal objects (not yet persisted) with status="suggested".
    """
    suggestions: list[Goal] = []
    today = date.today()

    expenses = profile.total_monthly_expenses or profile.monthly_expenses or 0
    has_expenses = expenses > 0

    # Priority 1: Emergency Fund
    if len(suggestions) < 3 and has_expenses and not _has_dismissed(user_id, "emergency"):
        target_amount = 6 * expenses
        if target_amount <= 0:
            target_amount = _TEMPLATE_DEFAULTS["emergency"]
        target_date = today + relativedelta(months=12)
        suggestions.append(Goal(
            user_id=user_id,
            name="Emergency Fund",
            template="emergency",
            target_amount=target_amount,
            target_date=target_date.isoformat(),
            status="suggested",
            description="6 months of expenses — your safety net if anything goes wrong",
        ))

    # Priority 2: Retirement
    age = profile.age or 0
    if len(suggestions) < 3 and age < 55 and has_expenses and not _has_dismissed(user_id, "retirement"):
        annual_expenses = expenses * 12
        target_amount = 25 * annual_expenses
        if target_amount <= 0:
            target_amount = _TEMPLATE_DEFAULTS["retirement"]
        # Target date: user's 60th birthday year (Jan 1 of that year)
        years_to_60 = 60 - age
        target_date = date(today.year + years_to_60, 1, 1)
        suggestions.append(Goal(
            user_id=user_id,
            name="Retirement",
            template="retirement",
            target_amount=target_amount,
            target_date=target_date.isoformat(),
            status="suggested",
            description=f"25× annual expenses — sustain your lifestyle from age 60",
        ))

    # Priority 3: House Down Payment
    if len(suggestions) < 3 and not _has_dismissed(user_id, "house"):
        marital = (profile.marital_status or "").strip().lower()
        if marital == "married" and not _has_real_estate(user_id):
            template_amount = _TEMPLATE_DEFAULTS["house"]
            target_amount = template_amount * 0.20  # 20% of template amount
            target_date = today + relativedelta(years=5)
            suggestions.append(Goal(
                user_id=user_id,
                name="House Down Payment",
                template="house",
                target_amount=target_amount,
                target_date=target_date.isoformat(),
                status="suggested",
                description="20% down payment to get you into your own home",
            ))

    # Priority 4: Child Education
    kids = profile.kids or 0
    if len(suggestions) < 3 and kids > 0 and not _has_dismissed(user_id, "education"):
        template_amount = _TEMPLATE_DEFAULTS["education"]
        target_amount = template_amount * kids
        target_date = today + relativedelta(years=18)
        suggestions.append(Goal(
            user_id=user_id,
            name="Child Education",
            template="education",
            target_amount=target_amount,
            target_date=target_date.isoformat(),
            status="suggested",
            description=f"Education fund for {kids} kid{'s' if kids > 1 else ''} — ₹25L each",
        ))

    # Priority 5: Travel or Car (single, age < 35)
    if len(suggestions) < 3 and not _has_dismissed(user_id, "travel") and not _has_dismissed(user_id, "car"):
        marital = (profile.marital_status or "").strip().lower()
        if marital == "single" and age < 35:
            existing_goals = load_goals(user_id)
            existing_templates = {g.template for g in existing_goals}
            target_date = today + relativedelta(years=2)

            if "car" not in existing_templates and not _has_dismissed(user_id, "travel"):
                # Suggest travel if no car goal exists
                target_amount = _TEMPLATE_DEFAULTS["travel"]
                suggestions.append(Goal(
                    user_id=user_id,
                    name="Travel Fund",
                    template="travel",
                    target_amount=target_amount,
                    target_date=target_date.isoformat(),
                    status="suggested",
                    description="Build a travel fund for your next adventure",
                ))
            elif "travel" not in existing_templates and not _has_dismissed(user_id, "car"):
                # Suggest car if no travel goal exists
                target_amount = _TEMPLATE_DEFAULTS["car"]
                suggestions.append(Goal(
                    user_id=user_id,
                    name="Car Fund",
                    template="car",
                    target_amount=target_amount,
                    target_date=target_date.isoformat(),
                    status="suggested",
                    description="Save up for your own car",
                ))

    return suggestions


def _has_dismissed(user_id: int, template: str) -> bool:
    """Check if a template was previously dismissed by the user.

    Args:
        user_id: The user's ID.
        template: The goal template key (e.g., "emergency", "retirement").

    Returns:
        True if the user has a dismissed goal with this template.
    """
    goals = load_goals(user_id)
    return any(g.template == template and g.status == "dismissed" for g in goals)


def _has_real_estate(user_id: int) -> bool:
    """Check if the user has any real estate assets.

    Args:
        user_id: The user's ID.

    Returns:
        True if the user has real estate assets in their portfolio.
    """
    assets = load_assets(user_id, "realestate")
    if assets:
        return True
    # Also check generic assets for real estate type
    all_assets = load_assets(user_id)
    for asset in all_assets:
        asset_type = asset.get("asset_type", "")
        if asset_type in ("realestate", "real_estate", "property"):
            return True
    return False


def generate_and_store_suggestions(user_id: int, profile: UserProfile) -> list[Goal]:
    """Generate goal suggestions and persist them atomically.

    Idempotent: if the user already has suggested goals, returns existing ones
    without regenerating.

    Atomic: if any storage operation fails, rolls back all suggestions.

    Args:
        user_id: The user's ID.
        profile: The user's financial profile.

    Returns:
        List of Goal objects that were stored (or already existed).

    Raises:
        RuntimeError: If storage fails (after rollback).
    """
    # Idempotency check: if user already has suggested goals, return them
    existing_goals = load_goals(user_id)
    existing_suggested = [g for g in existing_goals if g.status == "suggested"]
    if existing_suggested:
        return existing_suggested

    # Generate new suggestions
    suggestions = suggest_goals(profile, user_id)
    if not suggestions:
        return []

    # Store atomically — rollback all on failure
    stored_goals: list[Goal] = []
    try:
        for goal in suggestions:
            goal_id = save_goal(goal)
            goal.id = goal_id
            stored_goals.append(goal)
    except Exception as e:
        # Rollback: delete any goals we managed to save
        log.error(f"[goals] Failed to store suggestions for user {user_id}: {e}")
        _rollback_suggestions(stored_goals)
        raise RuntimeError(f"Failed to store goal suggestions: {e}") from e

    log.info(f"[goals] Generated {len(stored_goals)} suggestions for user {user_id}")
    return stored_goals


def _rollback_suggestions(goals: list[Goal]) -> None:
    """Delete goals that were partially saved during a failed atomic operation."""
    from finagent.storage.goal_ops import delete_goal
    for goal in goals:
        if goal.id:
            try:
                delete_goal(goal.id, goal.user_id)
            except Exception as rollback_err:
                log.error(f"[goals] Rollback failed for goal {goal.id}: {rollback_err}")
