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
import urllib.parse
import urllib.request

from finagent.mcp_server.context import CallContext, resolve_context_from_env, _make_error_response
from finagent.mcp_server.server import mcp

log = logging.getLogger("finagent.mcp_server.tools.mf_search")

_MFDATA_SEARCH_URL = "https://mfdata.in/api/v1/search"
_MFAPI_SEARCH_URL = "https://api.mfapi.in/mf/search"


# ---------------------------------------------------------------------------
# Search implementations
# ---------------------------------------------------------------------------


def _search_mfdata(query: str, limit: int) -> list[dict]:
    """Search mfdata.in — richer metadata (category, expense ratio, AMC)."""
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
                for item in result["data"][:limit]:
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


def _search_mfapi(query: str, limit: int) -> list[dict]:
    """Fallback search via mfapi.in — minimal metadata."""
    try:
        url = f"{_MFAPI_SEARCH_URL}?q={urllib.parse.quote(query)}"
        req = urllib.request.Request(url, headers={"User-Agent": "Arth/0.1"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
            if data:
                candidates = []
                for item in data[:limit]:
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


def _mf_search_impl(ctx: CallContext, query: str, limit: int, prefer_direct: bool) -> dict:
    """Core search implementation."""
    query = query.strip()
    if not query:
        return _make_error_response(
            "validation_error",
            "Please provide a fund name to search (query parameter).",
        )

    ctx.log.info("mf_search: searching for '%s' (limit=%d, prefer_direct=%s)", query, limit, prefer_direct)

    # Try mfdata.in first (richer data), fall back to mfapi.in
    candidates = _search_mfdata(query, limit=limit * 2)
    if not candidates:
        candidates = _search_mfapi(query, limit=limit * 2)

    if not candidates:
        return _make_error_response(
            "not_found",
            f"No mutual funds found matching '{query}'. "
            f"Try a more specific name (e.g., 'Parag Parikh Flexi Cap' instead of 'PPFAS').",
        )

    # If prefer_direct, sort direct plans first
    if prefer_direct:
        direct = [c for c in candidates if c.get("plan") == "direct"]
        regular = [c for c in candidates if c.get("plan") != "direct"]
        candidates = direct + regular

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
            summary += line + "\n"

    ctx.log.info("mf_search: found %d candidates for '%s'", len(candidates), query)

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
        "Search for mutual funds by name in the AMFI database. Returns matching "
        "funds with their AMFI code (scheme code), scheme name, category, plan "
        "type, AMC, and expense ratio.\n"
        "\n"
        "USE THIS TOOL FIRST to resolve a fund name into an amfi_code, then pass "
        "that amfi_code to mf_analyze for detailed performance/risk metrics.\n"
        "\n"
        "USE WHEN:\n"
        "- User asks about a specific fund by name (e.g., 'tell me about Parag "
        "Parikh Flexi Cap')\n"
        "- User wants to compare funds (search each, then analyze)\n"
        "- User asks 'which fund should I invest in' for a category — search the "
        "category keyword\n"
        "\n"
        "DO NOT USE WHEN:\n"
        "- User asks about their own portfolio holdings — use portfolio_view instead\n"
        "- You already have the amfi_code — go directly to mf_analyze\n"
        "\n"
        "TIPS:\n"
        "- Use specific names: 'Parag Parikh Flexi Cap' not 'PPFAS'\n"
        "- For category searches: 'small cap direct', 'flexi cap direct'\n"
        "- prefer_direct=true (default) ranks direct plans higher"
    )
)
def mf_search(
    query: str,
    user_id: int | None = None,
    limit: int = 5,
    prefer_direct: bool = True,
) -> dict:
    """Search for mutual funds by name in the AMFI database.

    Parameters:
    - query: Fund name keyword to search (e.g., "Parag Parikh Flexi Cap",
      "HDFC Mid-Cap", "small cap direct").
    - user_id: The user's ID (from the profile context).
    - limit: Maximum number of results to return (default: 5, max: 10).
    - prefer_direct: If true, ranks direct plan funds higher (default: true).
    """
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("mf_search auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    # Clamp limit
    limit = max(1, min(limit, 10))

    try:
        return _mf_search_impl(ctx, query, limit, prefer_direct)
    except Exception as exc:
        log.error("Unhandled exception in mf_search (user_id=%s): %s", ctx.user_id, str(exc))
        return _make_error_response(
            "tool_error",
            "Internal error in mf_search. The operation could not be completed.",
        )
