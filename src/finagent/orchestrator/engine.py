"""Orchestrator engine — thin shim after Milestone D cutover.

The legacy regex-based action dispatch has been removed. All chat turns now
flow through the ACP path in `finagent.kiro`.

This module retains only:
- `_maybe_suggest_emergency_fund` — auto-creates a suggested emergency fund goal.
"""
import logging

from finagent.storage import (
    load_goals, save_goal,
)

log = logging.getLogger("finagent")


def _maybe_suggest_emergency_fund(user_id: int, profile):
    """Auto-create a suggested emergency fund goal if none exists."""
    goals = load_goals(user_id)
    if any(g.template == "emergency" for g in goals):
        return  # already has one (active or suggested)
    target = round(profile.total_monthly_expenses * 6)
    if target <= 0:
        return
    from finagent.models.goal import Goal
    goal = Goal(
        user_id=user_id, name="Emergency Fund", template="emergency",
        target_amount=target, target_date="", status="suggested",
        growth_rate=0,  # auto-fills from template
    )
    gid = save_goal(goal)
    log.info(f"[orchestrator] auto-suggested emergency fund goal id={gid} target={target}")
