"""MCP tool: nps_lookup — NPS fund NAV and performance data.

Fetches latest NAV, historical NAV, and performance returns for National
Pension Scheme (NPS) funds using the npsnav.in public API.

The agent uses this tool when users ask about NPS funds, NPS NAV,
NPS performance, or want to compare NPS fund managers (PFMs).

Tool body MUST NOT call any LLM. Returns deterministic data from the
npsnav.in public API (free, no auth required).

Data source: https://npsnav.in (CC BY-NC 4.0 for data, AGPL-3.0 for code)
API docs: https://npsnav.in/nps-api
"""

import json
import logging
import urllib.request
from typing import Any

from finagent.mcp_server.context import CallContext, resolve_context_from_env, _make_error_response
from finagent.mcp_server.server import mcp

log = logging.getLogger("finagent.mcp_server.tools.nps_lookup")

_BASE_URL = "https://npsnav.in/api"
_REQUEST_TIMEOUT = 15


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------


def _fetch_json(url: str) -> dict | list | None:
    """Fetch JSON from npsnav.in API. Returns parsed data or None on failure."""
    try:
        req = urllib.request.Request(url, headers={
            "Accept": "application/json",
            "User-Agent": "Arth/0.1",
        })
        with urllib.request.urlopen(req, timeout=_REQUEST_TIMEOUT) as resp:
            return json.loads(resp.read().decode())
    except Exception as e:
        log.warning("npsnav.in fetch failed for %s: %s", url, e)
        return None


def _fetch_text(url: str) -> str | None:
    """Fetch plain text from npsnav.in API. Returns string or None."""
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Arth/0.1",
        })
        with urllib.request.urlopen(req, timeout=_REQUEST_TIMEOUT) as resp:
            return resp.read().decode().strip()
    except Exception as e:
        log.warning("npsnav.in fetch failed for %s: %s", url, e)
        return None


# ---------------------------------------------------------------------------
# Action implementations
# ---------------------------------------------------------------------------


def _action_nav(scheme_code: str) -> dict[str, Any]:
    """Get latest NAV for a single NPS fund."""
    data = _fetch_json(f"{_BASE_URL}/detailed/{scheme_code}")
    if not data:
        return _make_error_response(
            "not_found",
            f"Could not fetch data for NPS scheme code '{scheme_code}'. "
            f"Verify the code at https://npsnav.in/nps-funds-list",
        )

    # Build summary
    lines = [
        f"Fund: {data.get('Scheme Name', scheme_code)}",
        f"PFM: {data.get('PFM Name', 'Unknown')}",
        f"NAV: ₹{data.get('NAV', 'N/A')} (as of {data.get('Last Updated', 'N/A')})",
    ]

    returns_parts = []
    for period in ["1D", "7D", "1M", "3M", "6M", "1Y", "3Y", "5Y"]:
        val = data.get(period)
        if val is not None:
            returns_parts.append(f"{period}: {val}%")
    if returns_parts:
        lines.append(f"Returns — {', '.join(returns_parts)}")

    return {
        "agent_summary": "\n".join(lines),
        "fund_data": data,
        "ui_component": "nps_fund_card",
    }


def _action_search(query: str, limit: int) -> dict[str, Any]:
    """Search NPS schemes by name keyword."""
    schemes_data = _fetch_json(f"{_BASE_URL}/schemes")
    if not schemes_data or "data" not in schemes_data:
        return _make_error_response(
            "api_error",
            "Could not fetch NPS scheme list from npsnav.in. Try again later.",
        )

    # Filter by query — all words must match (case-insensitive)
    query_words = query.lower().split()
    matches = []
    for item in schemes_data["data"]:
        code, name = item[0], item[1]
        searchable = f"{code} {name}".lower()
        if all(word in searchable for word in query_words):
            matches.append({"scheme_code": code, "scheme_name": name})

    if not matches:
        return _make_error_response(
            "not_found",
            f"No NPS schemes found matching '{query}'. "
            f"Try broader terms like 'SBI', 'HDFC', 'Tier I', 'equity', etc.",
        )

    matches = matches[:limit]

    # Build summary
    if len(matches) == 1:
        m = matches[0]
        summary = f"Found: {m['scheme_name']} (Code: {m['scheme_code']})"
    else:
        summary = f"Found {len(matches)} NPS schemes matching '{query}':\n"
        for i, m in enumerate(matches, 1):
            summary += f"{i}. {m['scheme_name']} (Code: {m['scheme_code']})\n"

    return {
        "agent_summary": summary,
        "results": matches,
        "count": len(matches),
    }


def _action_compare(scheme_codes: list[str]) -> dict[str, Any]:
    """Compare multiple NPS funds side by side."""
    funds = []
    errors = []

    for code in scheme_codes:
        data = _fetch_json(f"{_BASE_URL}/detailed/{code}")
        if data:
            funds.append(data)
        else:
            errors.append(code)

    if not funds:
        return _make_error_response(
            "not_found",
            f"Could not fetch data for any of the provided scheme codes: {scheme_codes}. "
            f"Verify codes at https://npsnav.in/nps-funds-list",
        )

    # Build comparison summary
    lines = ["NPS Fund Comparison:"]
    lines.append(f"{'Fund':<45} {'NAV':>10} {'1Y':>8} {'3Y':>8} {'5Y':>8}")
    lines.append("-" * 85)

    for f in funds:
        name = (f.get("Scheme Name") or "Unknown")[:44]
        nav = f.get("NAV", "N/A")
        r1y = f.get("1Y", "N/A")
        r3y = f.get("3Y", "N/A")
        r5y = f.get("5Y", "N/A")
        lines.append(f"{name:<45} {nav:>10} {r1y:>7}% {r3y:>7}% {r5y:>7}%")

    if errors:
        lines.append(f"\nCould not fetch: {', '.join(errors)}")

    return {
        "agent_summary": "\n".join(lines),
        "funds": funds,
        "errors": errors,
        "ui_component": "nps_comparison_card",
    }


def _action_historical(scheme_code: str, last_n: int) -> dict[str, Any]:
    """Get historical NAV data for an NPS fund."""
    data = _fetch_json(f"{_BASE_URL}/historical/{scheme_code}")
    if not data or "data" not in data:
        return _make_error_response(
            "not_found",
            f"Could not fetch historical data for NPS scheme '{scheme_code}'.",
        )

    entries = data["data"][:last_n]
    metadata = data.get("metadata", {})

    if not entries:
        return _make_error_response(
            "not_found",
            f"No historical NAV entries found for '{scheme_code}'.",
        )

    # Summary
    latest = entries[0]
    oldest = entries[-1]
    lines = [
        f"Historical NAV for {scheme_code}:",
        f"Latest: ₹{latest['nav']} ({latest['date']})",
        f"Oldest in range: ₹{oldest['nav']} ({oldest['date']})",
        f"Data points: {len(entries)}",
    ]

    # Calculate simple return over the range
    if latest["nav"] and oldest["nav"]:
        change_pct = ((latest["nav"] - oldest["nav"]) / oldest["nav"]) * 100
        lines.append(f"Change over period: {change_pct:+.2f}%")

    return {
        "agent_summary": "\n".join(lines),
        "historical_data": entries,
        "metadata": metadata,
        "ui_component": "nps_historical_chart",
    }


def _action_all_funds() -> dict[str, Any]:
    """Get latest NAV for all NPS funds (summary view)."""
    data = _fetch_json(f"{_BASE_URL}/latest")
    if not data or "data" not in data:
        return _make_error_response(
            "api_error",
            "Could not fetch latest NPS fund data. Try again later.",
        )

    funds = data["data"]
    metadata = data.get("metadata", {})

    # Group by PFM for summary
    pfm_groups: dict[str, list] = {}
    for f in funds:
        pfm = f.get("PFM Name", "Unknown")
        pfm_groups.setdefault(pfm, []).append(f)

    lines = [
        f"All NPS Funds — {metadata.get('count', len(funds))} schemes",
        f"Last updated: {metadata.get('lastUpdated', 'N/A')}",
        "",
        "Fund Managers (PFMs):",
    ]
    for pfm, pfm_funds in sorted(pfm_groups.items()):
        lines.append(f"  • {pfm} — {len(pfm_funds)} schemes")

    return {
        "agent_summary": "\n".join(lines),
        "funds": funds,
        "metadata": metadata,
        "pfm_summary": {pfm: len(fs) for pfm, fs in pfm_groups.items()},
        "ui_component": "nps_all_funds_card",
    }


# ---------------------------------------------------------------------------
# MCP tool registration
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Look up NPS (National Pension Scheme) fund data — latest NAV, "
        "performance returns, historical NAV, and fund comparisons.\n"
        "\n"
        "ACTIONS:\n"
        "\n"
        '• "nav" — Get latest NAV + returns (1D to 5Y) for a single fund. '
        "Requires scheme_code.\n"
        '  USE WHEN: "what is the NAV of my NPS fund", "how is SBI NPS '
        'performing"\n'
        "\n"
        '• "search" — Find NPS schemes by name/keyword. Returns scheme codes '
        "you can use with other actions.\n"
        '  USE WHEN: "which NPS funds does HDFC manage", "show me NPS equity '
        'funds", "find NPS Tier I schemes"\n'
        "\n"
        '• "compare" — Compare multiple NPS funds side by side (NAV + returns). '
        "Requires scheme_codes list.\n"
        '  USE WHEN: "compare SBI vs HDFC NPS equity", "which PFM has better '
        'returns"\n'
        "\n"
        '• "historical" — Get historical NAV time series for a fund. '
        "Requires scheme_code.\n"
        '  USE WHEN: "show NPS NAV history", "NPS fund trend over last year"\n'
        "\n"
        '• "all_funds" — Get latest NAV for all NPS funds with PFM grouping.\n'
        '  USE WHEN: "list all NPS funds", "which PFMs are available"\n'
        "\n"
        "SCHEME CODES:\n"
        "NPS scheme codes follow the pattern SMxxxyyy (e.g., SM001001 for SBI "
        "Central Govt, SM008001 for HDFC Equity Tier I). Use the 'search' "
        "action first if you don't know the code.\n"
        "\n"
        "DATA SOURCE: npsnav.in — updated twice daily from NSDL/Protean.\n"
        "\n"
        "DO NOT USE for mutual funds — use mf_search/mf_analyze instead.\n"
        "DO NOT USE for portfolio holdings — use portfolio_view instead."
    )
)
def nps_lookup(
    action: str,
    user_id: int | None = None,
    scheme_code: str | None = None,
    scheme_codes: list[str] | None = None,
    query: str | None = None,
    limit: int = 10,
    last_n: int = 30,
) -> dict:
    """Look up NPS fund NAV and performance data.

    Parameters:
    - action: The operation to perform. One of:
        - "nav" — latest NAV + returns for one fund (requires scheme_code)
        - "search" — find schemes by keyword (requires query)
        - "compare" — compare multiple funds (requires scheme_codes)
        - "historical" — NAV history for one fund (requires scheme_code)
        - "all_funds" — latest NAV for all funds
    - user_id: The user's ID (from the profile context).
    - scheme_code: NPS scheme code (e.g., "SM001001"). Required for nav,
      historical actions.
    - scheme_codes: List of NPS scheme codes for comparison. Required for
      compare action. Max 5 funds.
    - query: Search keyword for finding schemes (e.g., "SBI equity",
      "HDFC Tier I"). Required for search action.
    - limit: Max results for search (default: 10, max: 20).
    - last_n: Number of historical data points to return (default: 30,
      max: 365). Most recent first.
    """
    # Authenticate
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("nps_lookup auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    # Validate action
    valid_actions = ("nav", "search", "compare", "historical", "all_funds")
    action = (action or "").strip().lower()
    if action not in valid_actions:
        return _make_error_response(
            "validation_error",
            f"Invalid action '{action}'. Must be one of: {valid_actions}",
        )

    ctx.log.info("nps_lookup: action=%s scheme_code=%s query=%s", action, scheme_code, query)

    try:
        if action == "nav":
            if not scheme_code:
                return _make_error_response(
                    "validation_error",
                    "scheme_code is required for 'nav' action. "
                    "Use action='search' first to find the scheme code.",
                )
            return _action_nav(scheme_code.strip().upper())

        elif action == "search":
            if not query:
                return _make_error_response(
                    "validation_error",
                    "query is required for 'search' action. "
                    "Try a PFM name (SBI, HDFC), fund type (equity, govt), or tier (Tier I, Tier II).",
                )
            limit = max(1, min(limit, 20))
            return _action_search(query.strip(), limit)

        elif action == "compare":
            if not scheme_codes or len(scheme_codes) < 2:
                return _make_error_response(
                    "validation_error",
                    "scheme_codes must contain at least 2 codes for comparison. "
                    "Use action='search' to find scheme codes first.",
                )
            scheme_codes = [c.strip().upper() for c in scheme_codes[:5]]
            return _action_compare(scheme_codes)

        elif action == "historical":
            if not scheme_code:
                return _make_error_response(
                    "validation_error",
                    "scheme_code is required for 'historical' action.",
                )
            last_n = max(1, min(last_n, 365))
            return _action_historical(scheme_code.strip().upper(), last_n)

        elif action == "all_funds":
            return _action_all_funds()

    except Exception as exc:
        log.error("Unhandled exception in nps_lookup (user_id=%s): %s", ctx.user_id, str(exc))
        return _make_error_response(
            "tool_error",
            "Internal error in nps_lookup. The operation could not be completed.",
        )

    # Should not reach here
    return _make_error_response("tool_error", "Unexpected state in nps_lookup.")
