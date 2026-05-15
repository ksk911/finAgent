"""MCP tool: insurance_search — search insurance plans by type and parameters.

Successor to `actions/search_term_insurance.py`, scoped for future expansion
to health insurance and other types. Only `term` is implemented in this
milestone; other types return a structured "not yet supported" error.

Lifts the existing search logic verbatim. No LLM call.

Validates: Requirement 5.3, 5.4, 16.5
"""

import json
import logging
from pathlib import Path
from typing import Literal

from finagent.mcp_server.context import CallContext, resolve_call_context, _make_error_response
from finagent.mcp_server.server import mcp
from finagent.storage import load_profile

log = logging.getLogger("finagent.mcp_server.tools.insurance_search")
_base_log = logging.getLogger("finagent.mcp_server.tools.insurance_search")

_DATA = Path(__file__).resolve().parent.parent.parent / "data" / "term_insurance_plans.json"


# ---------------------------------------------------------------------------
# Internal helpers (lifted from actions/search_term_insurance.py)
# ---------------------------------------------------------------------------


def _lookup_premium(table: dict, age: int, cover: int, gender: str = "M") -> int | None:
    """Find nearest premium from the static table."""
    cover_label = f"{cover // 10000000}Cr" if cover >= 10000000 else f"{cover // 100000}L"
    # Try exact match first, then nearby ages
    for a in [age, age - (age % 5), age - (age % 5) + 5]:
        key = f"{a}_{cover_label}_{gender}"
        if key in table:
            return table[key]
    return None


def _search_term(age: int, cover_amount: int, budget_monthly: int | None) -> dict:
    """Execute term insurance search logic.

    Lifted verbatim from actions/search_term_insurance.py::execute.
    Returns the structured tool response.
    """
    if not age:
        return _make_error_response(
            "validation_error",
            "Age is required to search term insurance plans. Please provide the user's age.",
        )

    if not cover_amount or cover_amount <= 0:
        return _make_error_response(
            "validation_error",
            "cover_amount must be a positive integer (in INR).",
        )

    plans = json.loads(_DATA.read_text())
    results = []
    for plan in plans:
        if age < plan["min_age"] or age > plan["max_age"]:
            continue
        if cover_amount < plan["min_cover"] or cover_amount > plan["max_cover"]:
            continue
        premium = _lookup_premium(plan["premium_table"], age, cover_amount)
        if not premium:
            continue
        results.append({
            "id": plan["id"],
            "name": plan["name"],
            "provider": plan["provider"],
            "type": "Pure Term" if plan["type"] == "term" else "Term + Return",
            "premium_monthly": premium,
            "premium_annual": premium * 12,
            "cover_amount": cover_amount,
            "csr": plan["claim_settlement_ratio"],
            "features": plan["features"],
            "url": plan["url"],
        })

    # Filter by budget if provided
    if budget_monthly and results:
        results = [r for r in results if r["premium_monthly"] <= budget_monthly]

    results.sort(key=lambda x: x["premium_monthly"])

    if not results:
        budget_note = f" within ₹{budget_monthly:,}/month budget" if budget_monthly else ""
        return _make_error_response(
            "not_found",
            f"No term insurance plans found for age {age}, cover ₹{cover_amount:,}{budget_note}. "
            "Try a different cover amount or budget.",
        )

    cover_label = f"₹{cover_amount // 10000000}Cr" if cover_amount >= 10000000 else f"₹{cover_amount // 100000}L"
    summary = f"Found {len(results)} term insurance plan{'s' if len(results) != 1 else ''} for age {age}, {cover_label} cover."
    if budget_monthly:
        summary += f" Filtered to plans within ₹{budget_monthly:,}/month."
    cheapest = results[0]
    summary += f" Cheapest: {cheapest['name']} at ₹{cheapest['premium_monthly']:,}/month."

    return {
        "agent_summary": summary,
        "ui_data": {
            "title": f"Term Insurance — {cover_label} cover, age {age}",
            "items": results,
        },
        "ui_component": "comparison_table",
    }


# ---------------------------------------------------------------------------
# Core implementation
# ---------------------------------------------------------------------------


def _insurance_search_impl(
    ctx: CallContext,
    type: str,
    cover_amount: int,
    budget_monthly: int | None,
    age: int | None,
) -> dict:
    """Core implementation — dispatches by insurance type."""

    # Only "term" is supported in this milestone
    if type != "term":
        return _make_error_response(
            "not_supported",
            f"Insurance type '{type}' is not yet supported. "
            "Currently only 'term' insurance search is available.",
        )

    # Auto-fill age from profile if not provided
    effective_age = age
    if not effective_age:
        profile = load_profile(ctx.user_id)
        if profile and profile.age:
            effective_age = int(profile.age)

    if not effective_age:
        return _make_error_response(
            "validation_error",
            "Age is required to search insurance plans. "
            "Please provide the user's age or ensure it is in their profile.",
        )

    ctx.log.info(
        "Searching term insurance: age=%s, cover=%s, budget=%s",
        effective_age, cover_amount, budget_monthly,
    )

    return _search_term(effective_age, cover_amount, budget_monthly)


# ---------------------------------------------------------------------------
# MCP tool registration
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Search insurance plans matching the user's age, cover requirement, and "
        "optional budget. Use this tool when the user asks about insurance options, "
        "wants to compare term insurance plans, or needs premium quotes for a "
        "specific cover amount. Do NOT use this tool for general insurance advice "
        "or explanations — only for searching and comparing specific plans. "
        "Currently supports 'term' insurance; other types (health) will return "
        "a not-yet-supported message."
    )
)
def insurance_search(
    envelope: dict,
    user_id: int,
    type: str = "term",
    cover_amount: int = 10000000,
    budget_monthly: int | None = None,
    age: int | None = None,
) -> dict:
    """Search insurance plans matching user criteria.

    Use this tool when the user asks about insurance options, wants to compare
    term insurance plans, or needs premium quotes for a specific cover amount.
    Currently supports term insurance only; health insurance will be added later.

    Do NOT use this tool for general insurance advice or explanations — only for
    searching and comparing specific plans with concrete parameters.

    Parameters:
    - type: Insurance type to search. Currently only "term" is supported.
      "health" and other types will return a not-yet-supported error.
    - cover_amount: Desired cover amount in INR (e.g. 10000000 for 1 Crore).
      Defaults to 1 Crore if not specified.
    - budget_monthly: Optional maximum monthly premium budget in INR. Plans
      exceeding this budget will be filtered out.
    - age: User's age in years. If not provided, auto-filled from the user's
      profile. Required for premium calculation.
    """
    # Authenticate via HMAC envelope
    try:
        ctx = resolve_call_context(envelope, user_id)
    except (ValueError, RuntimeError) as exc:
        _base_log.warning("Auth rejected: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    # Execute tool body with error handling
    try:
        return _insurance_search_impl(ctx, type, cover_amount, budget_monthly, age)
    except Exception as exc:
        _base_log.error(
            "Unhandled exception in insurance_search (user_id=%s): %s",
            ctx.user_id, str(exc),
        )
        return _make_error_response(
            "tool_error",
            "Internal error in insurance_search. The operation could not be completed.",
        )
