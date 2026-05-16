"""Orchestrator engine — thin shim after Milestone D cutover.

The legacy regex-based action dispatch (`handle_query`, `handle_query_stream`,
`_advisor_respond`, `_advisor_respond_stream`, `_parse_action_params`,
`_ACTION_RE`, `_OPTIONS_RE`, `_is_mf_query`, `AGENT_PROMPT`) has been removed.
All chat turns now flow through the ACP path in `finagent.agent`.

This module retains only:
- `_maybe_suggest_emergency_fund` — auto-creates a suggested emergency fund goal.
- `_maybe_extract_and_update` — continuous profile extraction from user messages.
- `_maybe_update_snapshot` — triggers snapshot regeneration on profile changes.
- Re-exports of `_build_profile_context`, `_extraction_hint`, and
  `_normalize_indian_numbers` from `finagent.agent.prompt_builder` for backward
  compatibility with existing tests and the reddit tool.
"""
import logging

from finagent.storage import (
    load_profile, save_profile, load_goals, save_goal,
    load_conversation,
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


async def _maybe_extract_and_update(query: str, user_id: int | None, profile) -> tuple[bool, dict]:
    """Try to extract profile data from the user's message. Returns (changed, extractions)."""
    from finagent.agents.onboarding import extract_profile_data, apply_extractions

    if not user_id or user_id <= 0 or not profile:
        return False, {}
    # Skip extraction for very short or clearly non-data messages
    if len(query) < 10 or query.startswith("/") or query == "__onboarding_init__":
        return False, {}

    recent = load_conversation(user_id, limit=3) if user_id and user_id > 0 else []
    extractions = await extract_profile_data(query, profile, recent_messages=recent)
    if not extractions:
        log.debug("[orchestrator] extraction: no data found in message")
        return False, {}

    changed = apply_extractions(profile, extractions)
    if changed:
        save_profile(profile)
        log.info(f"[orchestrator] extracted and saved: {list(extractions.keys())}")
        # Auto-create suggested emergency fund goal when expenses become available
        if profile.total_monthly_expenses > 0 and user_id and user_id > 0:
            _maybe_suggest_emergency_fund(user_id, profile)
    else:
        log.debug(f"[orchestrator] extraction found {list(extractions.keys())} but no changes")

    return changed, extractions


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
