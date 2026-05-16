"""Orchestrator engine — thin shim after Milestone D cutover.

The legacy regex-based action dispatch (`handle_query`, `handle_query_stream`,
`_advisor_respond`, `_advisor_respond_stream`, `_parse_action_params`,
`_ACTION_RE`, `_OPTIONS_RE`, `_is_mf_query`, `AGENT_PROMPT`) has been removed.
All chat turns now flow through the ACP path in `finagent.agent`.

Profile extraction (`extract_profile_data`, `_maybe_extract_and_update`) has
been removed — profile collection is now performed exclusively by the ACP agent
calling the `profile_collect` MCP tool (R16 #1).

This module retains only:
- `_maybe_suggest_emergency_fund` — auto-creates a suggested emergency fund goal.
- `_maybe_update_snapshot` — triggers snapshot regeneration on profile changes.
- Re-exports of `_build_profile_context`, `_extraction_hint`, and
  `_normalize_indian_numbers` from `finagent.agent.prompt_builder` for backward
  compatibility with existing tests and the reddit tool.
"""
import logging

from finagent.storage import (
    load_goals, save_goal,
)

# Re-export helpers moved to prompt_builder for backward compatibility
from finagent.agent.prompt_builder import (  # noqa: F401
    _build_profile_context,
    _extraction_hint,
    _normalize_indian_numbers,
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


async def _maybe_update_snapshot(user_id: int, profile, profile_changed: bool):
    """Trigger snapshot update if profile changed significantly.

    NOTE: The generate_snapshot action was removed in Milestone D. This function
    is now a no-op placeholder. Snapshot regeneration will be reintroduced via
    the MCP tool path in a future milestone.
    """
    if not user_id or user_id <= 0 or not profile_changed:
        return
    # Only regenerate if we have minimum data
    has_data = (profile.monthly_income > 0 or profile.monthly_expenses > 0) and profile.age > 0
    if not has_data:
        return
    # Snapshot generation removed — was: from finagent.actions.generate_snapshot import execute
    # Will be reintroduced via MCP tool in a future milestone.
    log.debug("[orchestrator] snapshot update skipped — generate_snapshot removed in Milestone D")
