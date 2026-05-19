"""PromptBuilder — assembles per-turn wrapped payload from DB state.

Builds: <context><profile>{json}</profile></context>\n\nUser: {text}

Reads profile, goals, and holdings via the storage layer at request time;
does not cache across turns.

Also hosts legacy helpers (`_build_profile_context`, `_extraction_hint`,
`_normalize_indian_numbers`) moved here from `orchestrator.engine` during
the Milestone D cutover.

Validates: Requirement 4.1, 4.2, 4.3, 14.3
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from typing import Any

from finagent.storage import (
    load_profile, load_goals, load_holdings, get_latest_snapshot,
    load_assets,
)
from finagent.analytics.freshness import get_confidence, freshness_label, get_stale_fields


def _profile_to_dict(user_id: int) -> dict[str, Any]:
    """Read profile, goals, holdings, and snapshot into a single dict for the prompt."""
    result: dict[str, Any] = {}

    # Profile fields
    profile = load_profile(user_id)
    if profile:
        profile_data = asdict(profile)
        # Remove internal/empty fields to keep the prompt lean
        profile_data.pop("user_id", None)
        result["profile"] = {k: v for k, v in profile_data.items() if v}
    else:
        result["profile"] = {}

    # Goals
    goals = load_goals(user_id)
    if goals:
        result["goals"] = [
            {k: v for k, v in asdict(g).items() if v and k != "user_id"}
            for g in goals
        ]

    # Holdings (summary — scheme name, value, units, xirr)
    holdings = load_holdings(user_id)
    if holdings:
        result["holdings"] = [
            {
                "scheme_name": h.scheme_name,
                "folio": h.folio,
                "current_value": h.current_value,
                "invested_value": h.invested_value,
                "units": h.units,
                "xirr": h.xirr,
                "category": h.category,
            }
            for h in holdings
        ]

    # Snapshot
    snapshot = get_latest_snapshot(user_id)
    if snapshot:
        result["snapshot"] = snapshot

    return result


def build(user_id: int, conversation_id: int, user_text: str) -> str:
    """Build the wrapped prompt payload for a single ACP turn.

    Returns a string of the form:
        <context>
        <profile>{profile_json}</profile>
        </context>

        User: {user_text}

    The profile_json includes profile fields, goals, holdings, and snapshot
    read fresh from the storage layer at call time. It also includes the
    user_id so the agent can pass it to tools if needed.

    Args:
        user_id: The authenticated user's ID.
        conversation_id: The conversation this turn belongs to (reserved for
            future per-conversation context; currently unused beyond logging).
        user_text: The clean user message text.

    Returns:
        The fully wrapped prompt string.
    """
    from finagent.tracing import get_tracer

    tracer = get_tracer()
    span = None
    if tracer is not None:
        span = tracer.start_as_current_span(
            "chain.prompt_builder.build",
            openinference_span_kind="chain",
        )
        span.__enter__()
        span.set_attributes({
            "user.id": str(user_id),
            "conversation.id": conversation_id,
        })

    try:
        context_data = _profile_to_dict(user_id)
        # Include user_id in the context so the agent can pass it to tools
        context_data["user_id"] = user_id
        profile_json = json.dumps(context_data, ensure_ascii=False, default=str)

        parts = ["<context>", f"<profile>{profile_json}</profile>", "</context>", "", f"User: {user_text}"]
        result = "\n".join(parts)

        if span is not None:
            span.set_output(f"prompt_length={len(result)}")

        return result
    except Exception:
        if span is not None:
            span.set_status("ERROR")
        raise
    finally:
        if span is not None:
            span.__exit__(None, None, None)


# ── Parse (inverse of build) ────────────────────────────────────────────────

# Regex patterns for parsing the wrapped prompt.
# Lenient on whitespace; tolerates absent snapshot.
_PROFILE_RE = re.compile(
    r"<context>\s*<profile>(.*?)</profile>",
    re.DOTALL,
)
_USER_TEXT_RE = re.compile(
    r"(?:^|\n)\s*User:\s?(.*)",
    re.DOTALL,
)


def parse(wrapped: str) -> dict[str, Any]:
    """Parse a wrapped prompt back into its components.

    Returns a dict with keys:
        - "profile": the parsed profile dict (or {} if absent/malformed)
        - "user_text": the user's message text

    This is the inverse of `build` for system-controlled inputs and is used
    by the round-trip property test (Requirement 14.3).

    The parser is lenient:
        - Tolerates extra whitespace around tags.
        - Tolerates an absent snapshot key in the profile JSON.
        - Returns empty profile dict if the JSON is malformed.
    """
    result: dict[str, Any] = {"profile": {}, "user_text": ""}

    # Extract profile JSON
    profile_match = _PROFILE_RE.search(wrapped)
    if profile_match:
        raw_json = profile_match.group(1).strip()
        try:
            result["profile"] = json.loads(raw_json)
        except (json.JSONDecodeError, ValueError):
            result["profile"] = {}

    # Extract user text
    user_match = _USER_TEXT_RE.search(wrapped)
    if user_match:
        result["user_text"] = user_match.group(1).strip()

    return result


# ── Legacy helpers (moved from orchestrator.engine during Milestone D) ───────

# Regex to normalize Indian-format numbers so LLM sees plain integers
_INR_NUM_RE = re.compile(r'₹\s*([\d,]+(?:\.\d+)?)')


def _normalize_indian_numbers(text: str) -> str:
    """Convert ₹7,20,00,000 → ₹72000000 so LLM doesn't misparse Indian grouping."""
    def _replace(m):
        num_str = m.group(1).replace(",", "")
        try:
            val = int(float(num_str))
            return f"₹{val}"
        except ValueError:
            return m.group(0)
    return _INR_NUM_RE.sub(_replace, text)


def _extraction_hint(extractions: dict) -> str:
    """Build a hint string from numeric extractions so advisor uses exact values."""
    nums = {k: v for k, v in extractions.items() if isinstance(v, (int, float)) and v > 0}
    parts = []
    if nums:
        parts.append("EXTRACTED NUMBERS (use these exact values, do NOT re-parse from user message): " +
                      ", ".join(f"{k}=₹{int(v)}" for k, v in nums.items()))
    pending = extractions.get("_pending", [])
    if pending:
        parts.append("INCOMPLETE DATA — ask the user for details: " + "; ".join(pending))
    return ("\n" + "\n".join(parts)) if parts else ""


def _build_profile_context(profile, user_id: int) -> tuple[str, str]:
    """Build profile JSON and missing-fields hint for the prompt.

    This is the legacy profile-context builder used by tests and the reddit tool.
    The ACP path uses `build()` instead.
    """
    if not profile:
        return "{}", "No profile data yet. Ask the user about their financial situation."

    # Compute derived fields
    income = profile.monthly_income
    expenses = profile.total_monthly_expenses or profile.monthly_expenses
    emis = profile.emis
    total_outflow = expenses + emis
    surplus = income - total_outflow if income else 0

    data = {
        "name": profile.name or None,
        "age": profile.age or None,
        "occupation": profile.occupation or None,
        "location": profile.location or None,
        "marital_status": profile.marital_status or None,
        "kids": profile.kids or None,
        "risk_tolerance": profile.risk_tolerance or None,
        "monthly_income": income or None,
        "monthly_expenses": expenses or None,
        "monthly_emis": emis or None,
        "monthly_surplus": surplus if income else None,
        "savings_rate": f"{profile.savings_rate:.0%}" if profile.savings_rate else None,
        "monthly_sip": profile.monthly_sip or None,
        "annual_bonus": profile.annual_bonus or None,
        "annual_rsu": profile.annual_rsu or None,
        "spouse_income": profile.spouse_income or None,
        "other_income": profile.other_income or None,
        "term_cover": profile.term_cover or None,
        "health_cover": profile.health_cover or None,
        "loans": profile.loans or None,
        "goals": profile.goals_mentioned or None,
    }
    # Append structured assets (FDs, ESOP, gold, etc.) — skip flat sections already above
    FLAT_TYPES = {"personal", "income", "expenses", "meta"}
    assets = load_assets(user_id) if user_id and user_id > 0 else []

    # Compute freshness before mutating the list
    stale = get_stale_fields(assets, threshold=0.5) if assets else []
    stale_sections = [s for s in stale if s["asset_type"] != "meta"]

    if assets:
        by_type = {}
        for a in assets:
            t = a.pop("asset_type", "other")
            a.pop("id", None)
            updated_at = a.pop("updated_at", None)
            if t in FLAT_TYPES:
                continue
            conf = get_confidence(t, updated_at)
            a["_freshness"] = freshness_label(conf)
            # Strip transaction-level detail from MF assets — advisor only needs summary.
            if t == "mf":
                a.pop("transactions", None)
            by_type.setdefault(t, []).append(a)
        if by_type:
            data["assets"] = by_type

    # Inject saved goals so LLM sees existing goals before creating new ones
    goals = load_goals(user_id) if user_id and user_id > 0 else []
    if goals:
        data["existing_goals"] = [
            {"id": g.id, "name": g.name, "template": g.template,
             "target_amount": g.target_amount, "target_date": g.target_date}
            for g in goals
        ]

    profile_json = json.dumps({k: v for k, v in data.items() if v}, separators=(',', ':'))

    # Identify gaps
    missing = []
    if not profile.monthly_income:
        missing.append("income")
    if not profile.monthly_expenses:
        missing.append("expenses")
    if not profile.age:
        missing.append("age")
    if not profile.risk_tolerance:
        missing.append("risk appetite")
    if not profile.term_cover and not profile.health_cover:
        missing.append("insurance details")
    if not profile.goals_mentioned:
        missing.append("financial goals")

    if missing:
        hint = f"Missing data: {', '.join(missing)}. Naturally weave questions about these into conversation when relevant — don't interrogate."
    else:
        hint = "Profile is complete. Focus on actionable advice."

    if stale_sections:
        stale_names = ", ".join(s["asset_type"] for s in stale_sections)
        hint += f"\nSTALE DATA (confirm before using in advice): {stale_names}. When advising on these topics, ask the user if the data is still current."

    return profile_json, hint
