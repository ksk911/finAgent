"""MCP tool: mf_search — find mutual funds by name in the AMFI database.

Resolves a fuzzy fund name keyword into one or more candidates with their
AMFI code (scheme code), scheme name, category, plan type, and AMC.

The agent uses the returned amfi_code to call mf_analyze for detailed metrics.

Tool body MUST NOT call any LLM (R16 #3, #5). Returns deterministic search
results from public AMFI/mfdata APIs.

Validates: Requirement 5.3, 16.3, 16.5
"""

import json
import logging
import re
import urllib.parse
import urllib.request

from finagent.mcp_server.context import CallContext, resolve_context_from_env, _make_error_response
from finagent.mcp_server.server import mcp

log = logging.getLogger("finagent.mcp_server.tools.mf_search")

_MFDATA_SEARCH_URL = "https://mfdata.in/api/v1/search"
_MFAPI_SEARCH_URL = "https://api.mfapi.in/mf/search"

_DIVIDEND_NAME_RE = re.compile(r"\b(idcw|dividend|reinvestment)\b", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Search implementations
# ---------------------------------------------------------------------------


def _search_mfdata(query: str) -> list[dict]:
    """Search mfdata.in — richer metadata (category, expense ratio, AMC).

    Returns all candidates the upstream API yielded; filtering and trimming
    happen in the caller.
    """
    try:
        url = f"{_MFDATA_SEARCH_URL}?q={urllib.parse.quote(query)}"
        req = urllib.request.Request(url, headers={
            "Accept": "application/json",
            "User-Agent": "Arth/0.1",
        })
        with urllib.request.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read().decode())
            if result.get("status") == "success" and result.get("data"):
                candidates = []
                for item in result["data"]:
                    candidates.append({
                        "amfi_code": str(item.get("amfi_code", "")),
                        "scheme_name": item.get("name", item.get("scheme_name", "")),
                        "category": item.get("category", ""),
                        "plan": item.get("plan_type", ""),
                        "amc": item.get("amc", ""),
                        "expense_ratio": round(float(item.get("expense_ratio", 0)) / 100, 4),
                    })
                return candidates
    except Exception as e:
        log.debug("mfdata.in search failed for '%s': %s", query, e)
    return []


def _search_mfapi(query: str) -> list[dict]:
    """Fallback search via mfapi.in — minimal metadata.

    Returns all candidates the upstream API yielded; filtering and trimming
    happen in the caller.
    """
    try:
        url = f"{_MFAPI_SEARCH_URL}?q={urllib.parse.quote(query)}"
        req = urllib.request.Request(url, headers={"User-Agent": "Arth/0.1"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
            if data:
                candidates = []
                for item in data:
                    name = item.get("schemeName", "")
                    candidates.append({
                        "amfi_code": str(item.get("schemeCode", "")),
                        "scheme_name": name,
                        "category": "",
                        "plan": "direct" if "direct" in name.lower() else "",
                        "amc": "",
                        "expense_ratio": 0,
                    })
                return candidates
    except Exception as e:
        log.debug("mfapi.in search failed for '%s': %s", query, e)
    return []


def _is_dividend_plan(candidate: dict) -> bool:
    """Detect dividend / IDCW / reinvestment-of-dividend plan rows.

    mfapi.in only returns scheme names; mfdata.in returns a structured
    plan_type field. Use both signals.
    """
    name = candidate.get("scheme_name") or ""
    if _DIVIDEND_NAME_RE.search(name):
        return True
    plan = (candidate.get("plan") or "").lower()
    if "dividend" in plan or "idcw" in plan:
        return True
    return False


def _mf_search_impl(
    ctx: CallContext,
    query: str,
    limit: int,
    prefer_direct: bool,
    include_dividend_plans: bool,
    direct_only: bool,
    sort_by: str,
) -> dict:
    """Core search implementation."""
    query = query.strip()
    if not query:
        return _make_error_response(
            "validation_error",
            "Please provide a fund name to search (query parameter).",
        )

    ctx.log.info(
        "mf_search: query=%r limit=%d prefer_direct=%s include_dividend=%s "
        "direct_only=%s sort_by=%s",
        query, limit, prefer_direct, include_dividend_plans, direct_only, sort_by,
    )

    candidates = _search_mfdata(query)
    if not candidates:
        candidates = _search_mfapi(query)

    if not candidates:
        return _make_error_response(
            "not_found",
            f"No mutual funds found matching '{query}'. "
            f"Try a more specific name (e.g., 'Parag Parikh Flexi Cap' instead of 'PPFAS').",
        )

    # Filters — applied before sort + trim so we don't truncate useful rows.
    pre_filter = len(candidates)
    if not include_dividend_plans:
        candidates = [c for c in candidates if not _is_dividend_plan(c)]
    if direct_only:
        candidates = [c for c in candidates if c.get("plan") == "direct"]

    if not candidates:
        return _make_error_response(
            "not_found",
            f"No mutual funds match '{query}' with the active filters "
            f"(direct_only={direct_only}, include_dividend_plans={include_dividend_plans}). "
            f"{pre_filter} candidate(s) were returned before filtering. "
            f"Try widening the search or relaxing filters.",
        )

    # Sort
    if sort_by == "expense_ratio":
        # Lower is better. Treat 0/missing as "unknown" → push to end.
        candidates.sort(
            key=lambda c: c.get("expense_ratio") or float("inf")
        )
    elif prefer_direct:
        direct = [c for c in candidates if c.get("plan") == "direct"]
        regular = [c for c in candidates if c.get("plan") != "direct"]
        candidates = direct + regular
    # sort_by == "relevance" with prefer_direct=False → upstream order

    # Trim to limit
    candidates = candidates[:limit]

    # Build agent summary
    if len(candidates) == 1:
        c = candidates[0]
        summary = f"Found: {c['scheme_name']} (AMFI: {c['amfi_code']})"
        if c.get("category"):
            summary += f", Category: {c['category']}"
    else:
        summary = f"Found {len(candidates)} funds matching '{query}':\n"
        for i, c in enumerate(candidates, 1):
            line = f"{i}. {c['scheme_name']} (AMFI: {c['amfi_code']})"
            if c.get("plan"):
                line += f" [{c['plan']}]"
            if c.get("expense_ratio"):
                line += f" — ER {c['expense_ratio'] * 100:.2f}%"
            summary += line + "\n"

    ctx.log.info("mf_search: returned %d candidates for '%s'", len(candidates), query)

    return {
        "agent_summary": summary,
        "results": candidates,
        "count": len(candidates),
    }


# ---------------------------------------------------------------------------
# MCP tool registration
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Search for mutual funds by name or category in the AMFI database. "
        "Returns matching funds with their AMFI code (scheme code), scheme "
        "name, category, plan type, AMC, and expense ratio.\n"
        "\n"
        "USE THIS TOOL FIRST to resolve a fund name into an amfi_code, then "
        "pass that amfi_code to mf_analyze for detailed performance/risk "
        "metrics.\n"
        "\n"
        "USE WHEN:\n"
        "- User asks about a specific fund by name (e.g., 'tell me about Parag "
        "Parikh Flexi Cap')\n"
        "- User wants the best/top funds in a category (e.g., 'best liquid "
        "funds', 'top small cap'). Set direct_only=True, "
        "include_dividend_plans=False, sort_by='expense_ratio' for these.\n"
        "- User wants to compare funds (search each, then analyze)\n"
        "\n"
        "DO NOT USE WHEN:\n"
        "- User asks about their own portfolio holdings — use portfolio_view "
        "instead\n"
        "- You already have the amfi_code — go directly to mf_analyze\n"
        "\n"
        "FILTERS:\n"
        "- include_dividend_plans (default True): Off-by-default filter is "
        "False, which drops Dividend / IDCW / Reinvestment rows. Keep True "
        "when looking up a specific fund the user might own.\n"
        "- direct_only (default False): Drops Regular plan rows. Set True "
        "for recommendation queries; leave False for lookups (users own "
        "Regular plans too).\n"
        "- sort_by ('relevance' default, or 'expense_ratio'): Within a "
        "category, lower expense ratio is monotonically better net of fees."
    )
)
def mf_search(
    query: str,
    user_id: int | None = None,
    limit: int = 5,
    prefer_direct: bool = True,
    include_dividend_plans: bool = True,
    direct_only: bool = False,
    sort_by: str = "relevance",
) -> dict:
    """Search for mutual funds by name in the AMFI database.

    Parameters:
    - query: Fund name keyword or category to search (e.g., "Parag Parikh
      Flexi Cap", "liquid", "small cap direct").
    - user_id: The user's ID (from the profile context).
    - limit: Maximum number of results to return (default: 5, max: 10).
    - prefer_direct: If true, ranks direct plan funds higher (default: true).
      Ignored when sort_by is set to anything other than 'relevance'.
    - include_dividend_plans: If false, drops Dividend / IDCW / Reinvestment
      plan rows (default: true — neutral, returns everything the API gives).
    - direct_only: If true, hard-filters to direct plans only (default: false
      — neutral). Use for recommendation queries.
    - sort_by: 'relevance' (default, upstream order modulated by
      prefer_direct) or 'expense_ratio' (ascending; lower is better).
    """
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("mf_search auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    # Clamp limit
    limit = max(1, min(limit, 10))

    if sort_by not in ("relevance", "expense_ratio"):
        return _make_error_response(
            "validation_error",
            f"Invalid sort_by={sort_by!r}. Use 'relevance' or 'expense_ratio'.",
        )

    try:
        return _mf_search_impl(
            ctx, query, limit, prefer_direct,
            include_dividend_plans, direct_only, sort_by,
        )
    except Exception as exc:
        log.error("Unhandled exception in mf_search (user_id=%s): %s", ctx.user_id, str(exc))
        return _make_error_response(
            "tool_error",
            "Internal error in mf_search. The operation could not be completed.",
        )
