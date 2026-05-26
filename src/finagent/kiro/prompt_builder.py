"""PromptBuilder — assembles per-turn wrapped payload from DB state.

Builds: <context><profile>{json}</profile></context>\n\nUser: {text}

Reads profile, goals, and holdings via the storage layer at request time;
does not cache across turns.

Validates: Requirement 4.1, 4.2, 4.3, 14.3
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from typing import Any

from finagent.storage import (
    load_profile, load_goals, load_holdings, get_latest_snapshot,
)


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


def build_context(user_id: int) -> str:
    """Build the system + context block only (no user text).

    Send this once at session creation so the model can cache the prefix.
    Subsequent turns should only send ``User: {text}``.
    """
    from finagent.tracing import get_tracer
    tracer = get_tracer()
    context_data = _profile_to_dict(user_id)
    context_data["user_id"] = user_id
    profile_json = json.dumps(context_data, ensure_ascii=False, default=str)
    parts = [
        "<system>",
        "You are Arth, an Indian personal finance advisor. You help users "
        "understand their investments, plan goals, and make better financial decisions.",
        "",
        "CRITICAL: ALWAYS use tools for financial data queries. NEVER answer from "
        "general knowledge when the user asks about fund performance, returns, risk, "
        "or portfolio data.",
        "",
        "TOOL ROUTING:",
        "- Fund performance/returns/risk → mf_search(query=...) to get amfi_code, "
        "then mf_analyze(amfi_code=..., aspects=[...])",
        "- User's own holdings/portfolio → portfolio_view(asset_type='mf')",
        "- 'How is my X fund doing' → portfolio_view(match='X') + mf_analyze",
        "- Goal creation/updates → goal_manage",
        "- Insurance queries → insurance_search",
        "",
        "Pass user_id from the profile context to every tool call.",
        "Never refuse to look up a fund. If the user asks about any fund, use the tools.",
        "Use ₹ for Indian Rupees. Format large numbers with commas (₹1,50,000).",
        "</system>",
        "",
        "<context>",
        f"<profile>{profile_json}</profile>",
        "</context>",
    ]
    return "\n".join(parts)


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
    span_cm = None
    if tracer is not None:
        span_cm = tracer.start_as_current_span(
            "chain.prompt_builder.build",
            openinference_span_kind="chain",
        )
        span = span_cm.__enter__()
        span.set_attributes({
            "user.id": str(user_id),
            "conversation.id": conversation_id,
        })

    try:
        context_data = _profile_to_dict(user_id)
        # Include user_id in the context so the agent can pass it to tools
        context_data["user_id"] = user_id
        profile_json = json.dumps(context_data, ensure_ascii=False, default=str)

        parts = [
            "<system>",
            "You are Arth, an Indian personal finance advisor. You help users "
            "understand their investments, plan goals, and make better financial decisions.",
            "",
            "CRITICAL: ALWAYS use tools for financial data queries. NEVER answer from "
            "general knowledge when the user asks about fund performance, returns, risk, "
            "or portfolio data.",
            "",
            "TOOL ROUTING:",
            "- Fund performance/returns/risk → mf_search(query=...) to get amfi_code, "
            "then mf_analyze(amfi_code=..., aspects=[...])",
            "- User's own holdings/portfolio → portfolio_view(asset_type='mf')",
            "- 'How is my X fund doing' → portfolio_view(match='X') + mf_analyze",
            "- Goal creation/updates → goal_manage",
            "- Insurance queries → insurance_search",
            "",
            "Pass user_id from the profile context to every tool call.",
            "Never refuse to look up a fund. If the user asks about any fund, use the tools.",
            "Use ₹ for Indian Rupees. Format large numbers with commas (₹1,50,000).",
            "</system>",
            "",
            "<context>",
            f"<profile>{profile_json}</profile>",
            "</context>",
            "",
            f"User: {user_text}",
        ]
        result = "\n".join(parts)

        if span is not None:
            span.set_output(f"prompt_length={len(result)}")

        return result
    except Exception:
        if span is not None:
            span.set_status("ERROR")
        raise
    finally:
        if span_cm is not None:
            span_cm.__exit__(None, None, None)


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
