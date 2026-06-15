"""MCP tool: mf_overlap — fund holdings, allocation, and overlap analysis.

Exposes three capabilities:
1. Holdings — stock-level portfolio of a single equity fund
2. Allocation — sector/market-cap/asset-class breakdown
3. Overlap — common stocks between two equity funds

Data source: Internal MF data API holdings endpoints (localhost:7600).
This fills the gap identified in mf-query-coverage-analysis.md where
stock-level overlap computation was not possible.

Tool body MUST NOT call any LLM (R16 #3, #5). Returns deterministic
data from the internal API.
"""

import json
import logging
import os
import urllib.parse
import urllib.request

from finagent.mcp_server.context import CallContext, resolve_context_from_env, _make_error_response
from finagent.mcp_server.server import mcp

log = logging.getLogger("finagent.mcp_server.tools.mf_overlap")

# Internal API base — same service as mf_search
_MF_API_BASE = os.environ.get("MF_API_BASE", "http://localhost:7600/api/mf")

# Valid allocation types
VALID_ALLOCATION_TYPES = ("sector", "market_cap", "asset_class")


# ---------------------------------------------------------------------------
# Internal API client
# ---------------------------------------------------------------------------


def _call_holdings_api(amfi_code: str) -> dict:
    """GET /api/mf/{amfi_code}/holdings — stock-level portfolio."""
    url = f"{_MF_API_BASE}/{amfi_code}/holdings"
    return _fetch_json(url)


def _call_allocation_api(amfi_code: str, alloc_type: str | None = None) -> dict:
    """GET /api/mf/{amfi_code}/allocation[?type=sector|market_cap|asset_class]."""
    url = f"{_MF_API_BASE}/{amfi_code}/allocation"
    if alloc_type:
        url += f"?type={urllib.parse.quote(alloc_type)}"
    return _fetch_json(url)


def _call_overlap_api(fund_a: str, fund_b: str) -> dict:
    """GET /api/mf/holdings/overlap?fund_a=...&fund_b=..."""
    params = urllib.parse.urlencode({"fund_a": fund_a, "fund_b": fund_b})
    url = f"{_MF_API_BASE}/holdings/overlap?{params}"
    return _fetch_json(url)


def _fetch_json(url: str) -> dict:
    """Fetch JSON from the internal MF API."""
    req = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "Arth-MCP/1.0",
    })
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode() if e.fp else ""
        log.error("Holdings API HTTP %d: %s (url=%s)", e.code, body[:200], url)
        raise
    except Exception as e:
        log.error("Holdings API request failed: %s (url=%s)", e, url)
        raise


# ---------------------------------------------------------------------------
# Summary builders
# ---------------------------------------------------------------------------


def _build_holdings_summary(amfi_code: str, data: dict) -> str:
    """Build agent-friendly text summary of fund holdings."""
    holdings = data.get("holdings", [])
    as_of = data.get("as_of_date", "")
    total = data.get("total_stocks", len(holdings))

    lines = [f"Holdings for AMFI {amfi_code}"]
    if as_of:
        lines[0] += f" — as of {as_of}"

    lines.append(f"Total stocks: {total}")

    # Show top 10 by weight (API returns sorted by pct_holding desc)
    top = holdings[:10] if len(holdings) > 10 else holdings
    lines.append("\nTop holdings:")
    for i, stock in enumerate(top, 1):
        name = stock.get("stock_name", "Unknown")
        weight = stock.get("pct_holding", 0)
        sector = stock.get("sector", "")
        line = f"  {i}. {name} — {weight:.2f}%"
        if sector:
            line += f" ({sector})"
        lines.append(line)

    if len(holdings) > 10:
        remaining_weight = sum(
            s.get("pct_holding", 0) for s in holdings[10:]
        )
        lines.append(f"  ... +{len(holdings) - 10} more stocks ({remaining_weight:.1f}% combined)")

    return "\n".join(lines)


def _build_allocation_summary(amfi_code: str, data: dict) -> str:
    """Build agent-friendly text summary of fund allocation."""
    as_of = data.get("as_of_date", "")
    lines = [f"Allocation for AMFI {amfi_code}"]
    if as_of:
        lines[0] += f" — as of {as_of}"

    for alloc_type in ("sector", "market_cap", "asset_class"):
        breakdown = data.get(alloc_type)
        if not breakdown:
            continue
        lines.append(f"\n{alloc_type.replace('_', ' ').title()}:")
        # API returns a dict {name: percentage}
        if isinstance(breakdown, dict):
            for name, pct in sorted(breakdown.items(), key=lambda x: -x[1]):
                lines.append(f"  • {name}: {pct:.1f}%")
        elif isinstance(breakdown, list):
            for item in breakdown:
                name = item.get("name", item.get("label", "Unknown"))
                pct = item.get("percentage", item.get("weight", 0))
                lines.append(f"  • {name}: {pct:.1f}%")

    return "\n".join(lines)


def _build_overlap_summary(fund_a: str, fund_b: str, data: dict) -> str:
    """Build agent-friendly text summary of fund overlap."""
    overlap_pct_a = data.get("overlap_pct_fund_a", 0)
    overlap_pct_b = data.get("overlap_pct_fund_b", 0)
    common_stocks = data.get("common_stocks", [])
    total_a = data.get("total_stocks_a", 0)
    total_b = data.get("total_stocks_b", 0)
    common_count = data.get("common_stocks_count", len(common_stocks))

    lines = [
        f"Overlap: AMFI {fund_a} ({total_a} stocks) vs AMFI {fund_b} ({total_b} stocks)",
        f"Common stocks: {common_count}",
        f"Overlap as % of Fund A holdings: {overlap_pct_a:.1f}%",
        f"Overlap as % of Fund B holdings: {overlap_pct_b:.1f}%",
    ]

    if common_stocks:
        lines.append("\nTop common holdings (weight in A / weight in B):")
        top = common_stocks[:10] if len(common_stocks) > 10 else common_stocks
        for i, stock in enumerate(top, 1):
            name = stock.get("stock_name", "Unknown")
            weight_a = stock.get("pct_in_fund_a", 0)
            weight_b = stock.get("pct_in_fund_b", 0)
            lines.append(f"  {i}. {name} — {weight_a:.2f}% / {weight_b:.2f}%")

    # Use the higher overlap % for the interpretation
    max_overlap = max(overlap_pct_a, overlap_pct_b)
    if max_overlap > 50:
        lines.append(f"\n⚠️ High overlap — these funds hold very similar stocks. Holding both adds limited diversification.")
    elif max_overlap > 30:
        lines.append(f"\n⚡ Moderate overlap — some duplication but meaningful differentiation exists.")
    else:
        lines.append(f"\n✅ Low overlap — these funds are well-diversified relative to each other.")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Core implementations
# ---------------------------------------------------------------------------


def _holdings_impl(ctx: CallContext, amfi_code: str) -> dict:
    """Fetch stock-level holdings for a fund."""
    ctx.log.info("mf_holdings: amfi_code=%s", amfi_code)

    try:
        data = _call_holdings_api(amfi_code)
    except Exception as exc:
        log.error("Holdings API call failed for %s: %s", amfi_code, exc)
        return _make_error_response(
            "api_error",
            f"Failed to fetch holdings for AMFI {amfi_code}. "
            f"The fund may not have holdings data (non-equity or too new).",
        )

    if not data or not data.get("holdings"):
        return _make_error_response(
            "no_data",
            f"No holdings data available for AMFI {amfi_code}. "
            f"This is typically available only for equity-oriented funds.",
        )

    summary = _build_holdings_summary(amfi_code, data)
    ctx.log.info("mf_holdings: returned %d stocks for %s",
                 len(data.get("holdings", [])), amfi_code)

    return {
        "agent_summary": summary,
        "data": data,
        "ui_component": "fund_holdings_card",
    }


def _allocation_impl(ctx: CallContext, amfi_code: str, alloc_type: str | None) -> dict:
    """Fetch allocation breakdown for a fund."""
    ctx.log.info("mf_allocation: amfi_code=%s type=%s", amfi_code, alloc_type)

    try:
        data = _call_allocation_api(amfi_code, alloc_type)
    except Exception as exc:
        log.error("Allocation API call failed for %s: %s", amfi_code, exc)
        return _make_error_response(
            "api_error",
            f"Failed to fetch allocation for AMFI {amfi_code}. "
            f"The data service is temporarily unavailable.",
        )

    if not data:
        return _make_error_response(
            "no_data",
            f"No allocation data available for AMFI {amfi_code}.",
        )

    summary = _build_allocation_summary(amfi_code, data)
    ctx.log.info("mf_allocation: complete for %s", amfi_code)

    return {
        "agent_summary": summary,
        "data": data,
        "ui_component": "fund_allocation_card",
    }


def _overlap_impl(ctx: CallContext, fund_a: str, fund_b: str) -> dict:
    """Compute stock-level overlap between two funds."""
    ctx.log.info("mf_overlap: fund_a=%s fund_b=%s", fund_a, fund_b)

    try:
        data = _call_overlap_api(fund_a, fund_b)
    except Exception as exc:
        log.error("Overlap API call failed for %s vs %s: %s", fund_a, fund_b, exc)
        return _make_error_response(
            "api_error",
            f"Failed to compute overlap between AMFI {fund_a} and {fund_b}. "
            f"Both funds must be equity-oriented with available holdings data.",
        )

    if not data:
        return _make_error_response(
            "no_data",
            f"No overlap data available for AMFI {fund_a} vs {fund_b}.",
        )

    summary = _build_overlap_summary(fund_a, fund_b, data)
    ctx.log.info(
        "mf_overlap: %s vs %s — overlap_a=%.1f%%, overlap_b=%.1f%%, common_stocks=%d",
        fund_a, fund_b,
        data.get("overlap_pct_fund_a", 0),
        data.get("overlap_pct_fund_b", 0),
        len(data.get("common_stocks", [])),
    )

    return {
        "agent_summary": summary,
        "data": data,
        "ui_component": "fund_overlap_card",
    }


# ---------------------------------------------------------------------------
# MCP tool registrations
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Get stock-level holdings of an equity mutual fund. Shows all stocks "
        "held by the fund with their weights (% of portfolio), sorted by "
        "weight. Requires an AMFI code — use mf_search first to resolve "
        "fund names.\n"
        "\n"
        "USE WHEN:\n"
        "- User asks 'what stocks does X fund hold?'\n"
        "- User asks 'top holdings of X fund'\n"
        "- User asks 'does X fund hold Reliance/HDFC Bank/etc?'\n"
        "- Before computing overlap — get holdings of individual funds first\n"
        "- User wants to check sector concentration within a fund\n"
        "\n"
        "WORKS BEST FOR: Equity and hybrid funds. Debt funds may not have "
        "stock-level data.\n"
        "\n"
        "WORKFLOW:\n"
        "1. Use mf_search to find the fund → get amfi_code\n"
        "2. Call mf_fund_holdings with that amfi_code\n"
        "\n"
        "DATA: Returns monthly holdings data (published with ~1 month lag). "
        "Includes stock name, weight %, and sector for each holding."
    )
)
def mf_fund_holdings(
    amfi_code: str,
    user_id: int | None = None,
) -> dict:
    """Get stock-level holdings of a mutual fund.

    Parameters:
    - amfi_code: The AMFI scheme code (e.g., "120505" for Axis Midcap).
      Get this from mf_search.
    - user_id: The user's ID (from the profile context).
    """
    # Authenticate
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("mf_fund_holdings auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    # Validate
    amfi_code = (amfi_code or "").strip()
    if not amfi_code:
        return _make_error_response(
            "validation_error",
            "amfi_code is required. Use mf_search to find the fund's AMFI code first.",
        )

    try:
        return _holdings_impl(ctx, amfi_code)
    except Exception as exc:
        log.error("Unhandled exception in mf_fund_holdings (user_id=%s): %s", ctx.user_id, str(exc))
        return _make_error_response(
            "tool_error",
            "Internal error in mf_fund_holdings. The operation could not be completed.",
        )


@mcp.tool(
    description=(
        "Get allocation breakdown of a mutual fund — sector-wise, market-cap, "
        "or asset-class distribution. Requires an AMFI code.\n"
        "\n"
        "USE WHEN:\n"
        "- User asks 'what sectors does X fund invest in?'\n"
        "- User asks 'large cap vs mid cap allocation in X fund'\n"
        "- User asks 'how much equity vs debt in X fund?'\n"
        "- User wants to check if a fund is too concentrated in one sector\n"
        "- Comparing sector/market-cap profiles of two funds\n"
        "\n"
        "ALLOCATION TYPES:\n"
        "- 'sector' — sector-wise breakdown (IT, Banking, Pharma, etc.)\n"
        "- 'market_cap' — large cap / mid cap / small cap split\n"
        "- 'asset_class' — equity / debt / cash / other split\n"
        "- None (default) — returns all three breakdowns\n"
        "\n"
        "WORKFLOW:\n"
        "1. Use mf_search to find the fund → get amfi_code\n"
        "2. Call mf_fund_allocation with amfi_code and optional type"
    )
)
def mf_fund_allocation(
    amfi_code: str,
    user_id: int | None = None,
    allocation_type: str | None = None,
) -> dict:
    """Get allocation breakdown of a mutual fund.

    Parameters:
    - amfi_code: The AMFI scheme code. Get this from mf_search.
    - user_id: The user's ID (from the profile context).
    - allocation_type: Type of allocation breakdown. One of:
        - 'sector' — sector-wise breakdown
        - 'market_cap' — large/mid/small cap split
        - 'asset_class' — equity/debt/cash split
        - None — returns all breakdowns (default)
    """
    # Authenticate
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("mf_fund_allocation auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    # Validate
    amfi_code = (amfi_code or "").strip()
    if not amfi_code:
        return _make_error_response(
            "validation_error",
            "amfi_code is required. Use mf_search to find the fund's AMFI code first.",
        )

    if allocation_type and allocation_type not in VALID_ALLOCATION_TYPES:
        return _make_error_response(
            "validation_error",
            f"Invalid allocation_type='{allocation_type}'. "
            f"Valid: {list(VALID_ALLOCATION_TYPES)} or None for all.",
        )

    try:
        return _allocation_impl(ctx, amfi_code, allocation_type)
    except Exception as exc:
        log.error("Unhandled exception in mf_fund_allocation (user_id=%s): %s", ctx.user_id, str(exc))
        return _make_error_response(
            "tool_error",
            "Internal error in mf_fund_allocation. The operation could not be completed.",
        )


@mcp.tool(
    description=(
        "Compare two equity mutual funds and compute their stock-level overlap. "
        "Returns the percentage of common holdings, a list of shared stocks "
        "with weights in each fund, and a diversification verdict.\n"
        "\n"
        "USE WHEN:\n"
        "- User asks 'do my funds overlap?'\n"
        "- User asks 'how similar are X and Y funds?'\n"
        "- User asks 'is it redundant to hold both X and Y?'\n"
        "- User asks 'should I consolidate X and Y?'\n"
        "- Portfolio has multiple funds in the same category\n"
        "- User wants to check diversification between two funds\n"
        "\n"
        "REQUIRES: Both funds must be equity-oriented with available holdings "
        "data. Use mf_search to get AMFI codes for both funds first.\n"
        "\n"
        "INTERPRETATION GUIDE:\n"
        "- >50% overlap: High — limited diversification benefit, consider "
        "consolidating\n"
        "- 30-50% overlap: Moderate — some duplication but meaningful "
        "differentiation\n"
        "- <30% overlap: Low — well-diversified, good to hold both\n"
        "\n"
        "WORKFLOW:\n"
        "1. Use mf_search to find both funds → get amfi_codes\n"
        "2. Call mf_fund_overlap with both amfi_codes\n"
        "\n"
        "COMMON SCENARIOS:\n"
        "- Two midcap funds → check if they hold same stocks\n"
        "- Index + active fund → check how much the active fund deviates\n"
        "- Same AMC different categories → usually low overlap\n"
        "- User has 10+ funds → compare pairs to find redundancy\n"
        "\n"
        "NOTE: For checking overlap across the user's ENTIRE portfolio "
        "(all their held funds), first use portfolio_view to list their "
        "holdings and get amfi_codes, then call this tool for fund pairs "
        "in the same category."
    )
)
def mf_fund_overlap(
    fund_a: str,
    fund_b: str,
    user_id: int | None = None,
) -> dict:
    """Compute stock-level overlap between two mutual funds.

    Parameters:
    - fund_a: AMFI code of the first fund (e.g., "120505" for Axis Midcap).
    - fund_b: AMFI code of the second fund (e.g., "119775" for Kotak Midcap).
    - user_id: The user's ID (from the profile context).
    """
    # Authenticate
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("mf_fund_overlap auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    # Validate
    fund_a = (fund_a or "").strip()
    fund_b = (fund_b or "").strip()

    if not fund_a or not fund_b:
        return _make_error_response(
            "validation_error",
            "Both fund_a and fund_b AMFI codes are required. "
            "Use mf_search to find fund AMFI codes first.",
        )

    if fund_a == fund_b:
        return _make_error_response(
            "validation_error",
            "fund_a and fund_b must be different funds. "
            "A fund compared with itself always has 100% overlap.",
        )

    try:
        return _overlap_impl(ctx, fund_a, fund_b)
    except Exception as exc:
        log.error("Unhandled exception in mf_fund_overlap (user_id=%s): %s", ctx.user_id, str(exc))
        return _make_error_response(
            "tool_error",
            "Internal error in mf_fund_overlap. The operation could not be completed.",
        )
