"""MCP tool: mf_search — find and compare mutual funds.

Searches mutual fund schemes by name, category, fund house, or fund manager.
Supports filtering by plan type, asset class, AUM, expense ratio, and sorting
by returns, risk metrics, or cost.

Data source: Internal MF data API (askarth.com/api/mf/search) which aggregates
AMFI scheme data, NAV-computed returns, and enriched metadata (AUM, expense
ratio, fund manager, benchmark, risk metrics).

Tool body MUST NOT call any LLM (R16 #3, #5). Returns deterministic search
results from the internal API.

Validates: Requirement 5.3, 16.3, 16.5
"""

import json
import logging
import os
import urllib.parse
import urllib.request

from finagent.mcp_server.context import CallContext, resolve_context_from_env, _make_error_response
from finagent.mcp_server.server import mcp

log = logging.getLogger("finagent.mcp_server.tools.mf_search")

# Internal API base — defaults to localhost for dev, overridden in prod
_MF_API_BASE = os.environ.get("MF_API_BASE", "http://localhost:7600/api/mf")

# Valid sort options
VALID_SORT_OPTIONS = (
    "relevance",
    "expense_ratio",
    "aum",
    "return_1m",
    "return_3m",
    "return_6m",
    "return_1y",
    "return_3y",
    "return_5y",
    "return_10y",
    "return_inception",
    "sharpe",
    "consistency",
    "max_drawdown",
    "volatility",
    "inception_date",
    "rolling_3y_min",
    "rolling_5y_median",
)

# Valid option values
VALID_OPTIONS = ("growth", "idcw")

# Valid asset classes
VALID_ASSET_CLASSES = ("equity", "debt", "hybrid", "other")


# ---------------------------------------------------------------------------
# Internal API client
# ---------------------------------------------------------------------------


def _call_mf_api(params: dict) -> dict:
    """Call the internal MF search API and return parsed JSON response.

    The internal API contract:
        GET /api/mf/search?query=...&limit=...&direct_only=...&...
        Returns: {
            "results": [...],
            "count": int,
            "total_matches": int
        }
    """
    # Remove None values
    clean_params = {k: v for k, v in params.items() if v is not None}

    # Convert booleans to lowercase strings for URL params
    for k, v in clean_params.items():
        if isinstance(v, bool):
            clean_params[k] = "true" if v else "false"

    query_string = urllib.parse.urlencode(clean_params)
    url = f"{_MF_API_BASE}/search?{query_string}"

    req = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "Arth-MCP/1.0",
    })

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode() if e.fp else ""
        log.error("MF API HTTP %d: %s", e.code, body[:200])
        raise
    except Exception as e:
        log.error("MF API request failed: %s", e)
        raise


# ---------------------------------------------------------------------------
# Summary builder
# ---------------------------------------------------------------------------


def _build_agent_summary(results: list, query: str, sort_by: str, count: int, total_matches: int = 0) -> str:
    """Build a concise text summary for the agent."""
    if count == 0:
        return f"No funds found matching '{query}'."

    if count == 1:
        c = results[0]
        summary = f"Found: {c['scheme_name']} (AMFI: {c['amfi_code']})"
        if c.get("category"):
            summary += f"\nCategory: {c['category']}"
        if c.get("expense_ratio"):
            summary += f" | ER: {c['expense_ratio']:.2f}%"
        if c.get("aum_cr"):
            summary += f" | AUM: ₹{c['aum_cr']:,.0f} Cr"
        if total_matches > count:
            summary += f"\n({total_matches} total matches available)"
        return summary

    # Multiple results
    sort_label = {
        "relevance": "",
        "expense_ratio": "sorted by expense ratio (lowest first)",
        "aum": "sorted by AUM (largest first)",
        "return_1m": "sorted by 1M return",
        "return_3m": "sorted by 3M return",
        "return_6m": "sorted by 6M return",
        "return_1y": "sorted by 1Y return",
        "return_3y": "sorted by 3Y return",
        "return_5y": "sorted by 5Y return",
        "return_10y": "sorted by 10Y return",
        "return_inception": "sorted by since-inception return",
        "sharpe": "sorted by Sharpe ratio",
        "consistency": "sorted by consistency score",
        "max_drawdown": "sorted by max drawdown (lowest first)",
        "volatility": "sorted by volatility (lowest first)",
        "inception_date": "sorted by fund age (oldest first)",
        "rolling_3y_min": "sorted by best worst-case 3Y return",
        "rolling_5y_median": "sorted by median 5Y rolling return",
    }.get(sort_by, "")

    header = f"Found {count} funds matching '{query}'"
    if total_matches > count:
        header += f" (showing {count} of {total_matches} total)"
    if sort_label:
        header += f" ({sort_label})"
    header += ":\n"

    lines = [header]
    for i, c in enumerate(results, 1):
        line = f"{i}. {c['scheme_name']} (AMFI: {c['amfi_code']})"

        # Add the most relevant metric based on sort
        details = []
        if c.get("plan"):
            details.append(c["plan"])
        if sort_by in ("return_1m", "return_3m", "return_6m", "return_1y", "return_3y", "return_5y", "return_10y", "return_inception"):
            val = c.get(sort_by)
            if val is not None:
                label = sort_by.replace("return_", "").upper()
                details.append(f"{label}: {val}%")
        elif sort_by == "expense_ratio" and c.get("expense_ratio"):
            details.append(f"ER: {c['expense_ratio']:.2f}%")
        elif sort_by == "aum" and c.get("aum_cr"):
            details.append(f"AUM: ₹{c['aum_cr']:,.0f} Cr")
        elif sort_by == "sharpe" and c.get("sharpe_ratio") is not None:
            details.append(f"Sharpe: {c['sharpe_ratio']}")
        elif sort_by == "inception_date" and c.get("inception_date"):
            details.append(f"Since: {c['inception_date']}")
        elif sort_by == "rolling_3y_min" and c.get("rolling_3y_min") is not None:
            details.append(f"Worst 3Y: {c['rolling_3y_min']}%")
        elif sort_by == "rolling_5y_median" and c.get("rolling_5y_median") is not None:
            details.append(f"Median 5Y: {c['rolling_5y_median']}%")
        else:
            # Default: show return_3y and ER if available
            if c.get("return_3y") is not None:
                details.append(f"3Y: {c['return_3y']}%")
            if c.get("expense_ratio"):
                details.append(f"ER: {c['expense_ratio']:.2f}%")
            if c.get("aum_cr"):
                details.append(f"AUM: ₹{c['aum_cr']:,.0f} Cr")

        if details:
            line += f" [{', '.join(details)}]"
        lines.append(line)

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Core implementation
# ---------------------------------------------------------------------------


def _mf_search_impl(
    ctx: CallContext,
    query: str,
    limit: int,
    direct_only: bool,
    include_dividend_plans: bool,
    sort_by: str,
    asset_class: str | None,
    sub_category: str | None,
    min_aum: float | None,
    max_expense_ratio: float | None,
    fund_house: str | None,
    offset: int,
    include_inactive: bool,
    option: str | None,
    min_return_3y: float | None,
    min_return_5y: float | None,
    min_inception_years: float | None,
) -> dict:
    """Core search implementation — calls internal MF API."""
    query = query.strip()
    if not query and not sub_category:
        return _make_error_response(
            "validation_error",
            "Please provide a fund name, category, or keyword to search. "
            "For category-based discovery, use the sub_category filter.",
        )

    ctx.log.info(
        "mf_search: query=%r limit=%d offset=%d direct_only=%s sort_by=%s",
        query, limit, offset, direct_only, sort_by,
    )

    # Build API params
    params = {
        "query": query,
        "limit": limit,
        "offset": offset,
        "direct_only": direct_only,
        "include_dividend": include_dividend_plans,
        "sort_by": sort_by,
        "asset_class": asset_class,
        "sub_category": sub_category,
        "min_aum": min_aum,
        "max_expense_ratio": max_expense_ratio,
        "fund_house": fund_house,
        "include_inactive": include_inactive,
        "option": option,
        "min_return_3y": min_return_3y,
        "min_return_5y": min_return_5y,
        "min_inception_years": min_inception_years,
    }

    try:
        api_response = _call_mf_api(params)
    except Exception as exc:
        log.error("MF API call failed: %s", exc)
        return _make_error_response(
            "api_error",
            f"Failed to search mutual funds. The data service is temporarily unavailable.",
        )

    results = api_response.get("results", [])
    count = api_response.get("count", len(results))
    total_matches = api_response.get("total_matches", count)

    if not results:
        return _make_error_response(
            "not_found",
            f"No mutual funds found matching '{query}' with the active filters. "
            f"Try a broader search or relax filters.",
        )

    # Build summary
    agent_summary = _build_agent_summary(results, query, sort_by, count, total_matches)

    ctx.log.info("mf_search: returned %d results for '%s' (total_matches=%d)", count, query, total_matches)

    return {
        "agent_summary": agent_summary,
        "results": results,
        "count": count,
        "total_matches": total_matches,
    }


# ---------------------------------------------------------------------------
# MCP tool registration
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Search for mutual funds by name, category, fund house, or fund "
        "manager. Returns matching funds with comprehensive metadata including "
        "returns, risk metrics, expense ratio, AUM, and benchmark.\n"
        "\n"
        "USE THIS TOOL FIRST to find funds and get amfi_codes. Then use "
        "mf_analyze for deep-dive analysis (SIP simulations, stress tests, "
        "rolling returns).\n"
        "\n"
        "USE WHEN:\n"
        "- User asks about a specific fund by name\n"
        "- User wants best/top funds in a category (set direct_only=True, "
        "include_dividend_plans=False, sort by returns or expense_ratio)\n"
        "- User wants to compare funds across a category\n"
        "- User asks 'cheapest index fund' (sort_by='expense_ratio')\n"
        "- User asks 'best performing small cap' (sort_by='return_3y')\n"
        "- User asks 'lowest risk large cap' (sort_by='volatility')\n"
        "- User asks about a fund house ('show me HDFC funds')\n"
        "\n"
        "DO NOT USE WHEN:\n"
        "- User asks about their own holdings — use portfolio_view\n"
        "- You already have the amfi_code and need deep analysis — use "
        "mf_analyze\n"
        "\n"
        "SORT OPTIONS:\n"
        "- 'relevance' (default) — best text match + AUM weighted\n"
        "- 'expense_ratio' — lowest first (cheapest)\n"
        "- 'aum' — largest first (most popular)\n"
        "- 'return_1m' / 'return_3m' / 'return_6m' — short-term returns\n"
        "- 'return_1y' / 'return_3y' / 'return_5y' — medium-term returns\n"
        "- 'return_10y' / 'return_inception' — long-term returns\n"
        "- 'sharpe' — highest Sharpe ratio first (risk-adjusted)\n"
        "- 'consistency' — highest consistency score first\n"
        "- 'max_drawdown' — lowest drawdown first (safest)\n"
        "- 'volatility' — lowest volatility first (smoothest)\n"
        "- 'inception_date' — oldest first (track record screening)\n"
        "- 'rolling_3y_min' — highest worst-case 3Y return first\n"
        "- 'rolling_5y_median' — highest median 5Y rolling return first\n"
        "\n"
        "FILTERS:\n"
        "- direct_only: Set True for recommendations (default False)\n"
        "- include_dividend_plans: Set False to hide IDCW (default True)\n"
        "- option: 'growth' or 'idcw' — explicit plan option filter "
        "(overrides include_dividend_plans)\n"
        "- asset_class: 'equity', 'debt', 'hybrid', or 'other'\n"
        "- sub_category: e.g. 'flexi_cap', 'large_cap', 'liquid', 'elss'\n"
        "- min_aum: Minimum AUM in crores (e.g. 1000)\n"
        "- max_expense_ratio: Max ER as decimal (e.g. 0.005 for 0.5%)\n"
        "- fund_house: Filter by AMC name (e.g. 'HDFC')\n"
        "- min_return_3y: Minimum 3Y CAGR % (e.g. 12.0)\n"
        "- min_return_5y: Minimum 5Y CAGR % (e.g. 10.0)\n"
        "- min_inception_years: Minimum fund age in years (e.g. 5)\n"
        "- include_inactive: Set True to include closed/merged schemes\n"
        "\n"
        "CATEGORY SEARCH — IMPORTANT:\n"
        "When the user asks about a fund category (e.g. 'aggressive hybrid', \n"
        "'large cap', 'liquid fund'), use `sub_category` filter with query='' \n"
        "instead of putting category names in `query`. The `query` param does \n"
        "broad text matching which returns noisy results. `sub_category` does \n"
        "exact matching and is much more reliable.\n"
        "\n"
        "Valid sub_category values:\n"
        "- Equity: large_cap, mid_cap, small_cap, flexi_cap, multi_cap, \n"
        "  large_mid_cap, focused, elss, value, contra, dividend_yield, \n"
        "  sectoral, index, etf\n"
        "- Debt: liquid, overnight, ultra_short, low_duration, \n"
        "  short_duration, medium_duration, medium_to_long, long_duration, \n"
        "  dynamic_bond, corporate_bond, credit_risk, banking_psu, gilt, \n"
        "  floater, money_market\n"
        "- Hybrid: aggressive_hybrid, conservative_hybrid, \n"
        "  balanced_advantage, balanced_hybrid, multi_asset, arbitrage, \n"
        "  equity_savings\n"
        "- Other: children, retirement, other\n"
        "\n"
        "EXAMPLES:\n"
        "- 'best aggressive hybrid fund' → query='', "
        "sub_category='aggressive_hybrid', direct_only=True, sort_by='sharpe'\n"
        "- 'top large cap funds' → query='', sub_category='large_cap', "
        "direct_only=True, sort_by='return_3y'\n"
        "- 'cheapest liquid fund' → query='', sub_category='liquid', "
        "direct_only=True, sort_by='expense_ratio'\n"
        "- 'Parag Parikh Flexi Cap' → query='Parag Parikh Flexi Cap' "
        "(specific fund by name — use query)\n"
        "\n"
        "RULE: Use `query` ONLY for specific fund/AMC name searches. "
        "For category-based discovery, ALWAYS use sub_category with query=''.\n"
        "\n"
        "PAGINATION:\n"
        "- limit: Max results per page (default 5, max 100)\n"
        "- offset: Skip N results for pagination (default 0)\n"
        "\n"
        "RESPONSE includes per fund: scheme_name, amfi_code, fund_house, "
        "category, sub_category, plan, option, isin, asset_class, benchmark, "
        "risk_rating, aum_cr, expense_ratio, exit_load, fund_manager, "
        "return_1m/3m/6m/1y/3y/5y/10y/inception, volatility, sharpe_ratio, "
        "max_drawdown, rolling_3y_min/median/max, rolling_5y_min/median/max, "
        "inception_date, nav, nav_date.\n"
        "\n"
        "RESPONSE also includes total_matches (total funds matching filters, "
        "may be greater than count/limit — use offset to paginate)."
    )
)
def mf_search(
    query: str,
    user_id: int | None = None,
    limit: int = 5,
    offset: int = 0,
    direct_only: bool = False,
    include_dividend_plans: bool = True,
    sort_by: str = "relevance",
    asset_class: str | None = None,
    sub_category: str | None = None,
    min_aum: float | None = None,
    max_expense_ratio: float | None = None,
    fund_house: str | None = None,
    option: str | None = None,
    min_return_3y: float | None = None,
    min_return_5y: float | None = None,
    min_inception_years: float | None = None,
    include_inactive: bool = False,
) -> dict:
    """Search for mutual funds with comprehensive filtering and sorting.

    Parameters:
    - query: Fund name, category keyword, fund house, or fund manager name.
      Examples: "Parag Parikh Flexi Cap", "liquid", "HDFC", "small cap".
    - user_id: The user's ID (from the profile context).
    - limit: Max results to return (default 5, max 100).
    - offset: Pagination offset — skip this many results (default 0).
      Use with limit to paginate through large result sets.
    - direct_only: If True, only returns direct plan funds (default False).
      Set True for recommendation queries.
    - include_dividend_plans: If False, drops IDCW/Dividend plans (default True).
    - sort_by: How to rank results. One of: 'relevance', 'expense_ratio',
      'aum', 'return_1m', 'return_3m', 'return_6m', 'return_1y', 'return_3y',
      'return_5y', 'return_10y', 'return_inception', 'sharpe', 'consistency',
      'max_drawdown', 'volatility', 'inception_date', 'rolling_3y_min',
      'rolling_5y_median'.
    - asset_class: Filter by asset class — 'equity', 'debt', 'hybrid', 'other'.
    - sub_category: Filter by SEBI sub-category — e.g. 'flexi_cap', 'large_cap',
      'small_cap', 'mid_cap', 'liquid', 'elss', 'gilt', 'money_market'.
    - min_aum: Minimum AUM in crores. Use to exclude tiny/new funds.
    - max_expense_ratio: Maximum expense ratio as decimal (0.005 = 0.5%).
    - fund_house: Filter by AMC/fund house name (partial match).
    - option: Filter by plan option — 'growth' or 'idcw'. Overrides
      include_dividend_plans when set.
    - min_return_3y: Minimum 3Y CAGR in percent (e.g. 12.0 for 12%).
    - min_return_5y: Minimum 5Y CAGR in percent (e.g. 10.0 for 10%).
    - min_inception_years: Minimum fund age in years (e.g. 5 for funds
      with at least 5 years of track record).
    - include_inactive: If True, includes closed/merged schemes (default False).
    """
    # Authenticate
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("mf_search auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    # Validate limit
    limit = max(1, min(limit, 100))

    # Validate offset
    offset = max(0, offset)

    # Validate sort_by
    if sort_by not in VALID_SORT_OPTIONS:
        return _make_error_response(
            "validation_error",
            f"Invalid sort_by='{sort_by}'. Valid options: {list(VALID_SORT_OPTIONS)}",
        )

    # Validate asset_class
    if asset_class and asset_class not in VALID_ASSET_CLASSES:
        return _make_error_response(
            "validation_error",
            f"Invalid asset_class='{asset_class}'. Valid: {list(VALID_ASSET_CLASSES)}",
        )

    # Validate option
    if option and option not in VALID_OPTIONS:
        return _make_error_response(
            "validation_error",
            f"Invalid option='{option}'. Valid: {list(VALID_OPTIONS)}",
        )

    try:
        return _mf_search_impl(
            ctx, query, limit, direct_only, include_dividend_plans,
            sort_by, asset_class, sub_category, min_aum,
            max_expense_ratio, fund_house, offset, include_inactive,
            option, min_return_3y, min_return_5y, min_inception_years,
        )
    except Exception as exc:
        log.error("Unhandled exception in mf_search (user_id=%s): %s", ctx.user_id, str(exc))
        return _make_error_response(
            "tool_error",
            "Internal error in mf_search. The operation could not be completed.",
        )
