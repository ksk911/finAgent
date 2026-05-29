"""MCP tool: portfolio_view — central portfolio data tool.

Returns the user's own financial data across asset classes. For mutual funds,
returns holdings with invested value, current value, XIRR, transactions, and
portfolio-level aggregates. Extensible to FDs, gold, real estate, insurance,
loans as those asset types are added.

Tool body MUST NOT call any LLM (R16 #3, #5). Returns deterministic data
from the user's stored portfolio.

Validates: Requirement 5.3, 5.4, 16.3, 16.5
"""

import logging
from difflib import SequenceMatcher

from finagent.mcp_server.context import CallContext, resolve_context_from_env, _make_error_response
from finagent.mcp_server.server import mcp
from finagent.storage import load_mf_assets, load_assets

log = logging.getLogger("finagent.mcp_server.tools.portfolio_view")


# ---------------------------------------------------------------------------
# MF portfolio helpers
# ---------------------------------------------------------------------------


def _find_holding(match_kw: str, holdings: list):
    """Find a holding by substring match, then fuzzy fallback."""
    kw = match_kw.strip().lower()
    # Exact substring match first
    matched = next((h for h in holdings if kw in h.scheme_name.lower()), None)
    if matched:
        return matched

    # Fuzzy fallback
    kw_prefix = kw.split(" - ")[0].strip()
    for h in holdings:
        sn = h.scheme_name.lower().split(" - ")[0].strip()
        if sn.startswith(kw_prefix) or kw_prefix.startswith(sn):
            return h
        if SequenceMatcher(None, sn, kw_prefix).ratio() > 0.7:
            return h

    return None


def _holding_detail(holding) -> dict:
    """Full detail for a single MF holding."""
    detail = {
        "scheme_name": holding.scheme_name,
        "amfi_code": holding.amfi_code or None,
        "folio": holding.folio or None,
        "amc": holding.amc or None,
        "plan": holding.plan or None,
        "category": getattr(holding, "category", None) or None,
        "units": holding.units,
        "nav": holding.nav,
        "current_value": holding.current_value,
        "invested_value": holding.invested_value,
        "gain": round(holding.current_value - holding.invested_value, 2),
        "gain_pct": round((holding.current_value / holding.invested_value - 1) * 100, 1) if holding.invested_value > 0 else 0,
        "xirr": getattr(holding, "xirr", None) or None,
        "expense_ratio": holding.expense_ratio,
        "nav_date": getattr(holding, "nav_date", None) or None,
        "day_change_pct": getattr(holding, "day_change_pct", None) or None,
        "morningstar": getattr(holding, "morningstar", None) or None,
        "aum": getattr(holding, "aum", None) or None,
        "risk_label": getattr(holding, "risk_label", None) or None,
        "transaction_count": len(holding.transactions or []),
        "recent_transactions": [
            {
                "date": str(t.date),
                "type": t.type,
                "amount": t.amount,
                "units": t.units,
                "nav": t.nav,
            }
            for t in (holding.transactions or [])[-10:]
        ],
    }
    # Remove None values for cleaner output
    return {k: v for k, v in detail.items() if v is not None}


def _mf_portfolio_summary(holdings: list) -> dict:
    """Compute portfolio-level MF summary."""
    total_value = sum(h.current_value for h in holdings)
    total_invested = sum(h.invested_value for h in holdings)
    total_expense = sum(h.annual_expense for h in holdings)

    overview = {
        "total_value": total_value,
        "total_invested": total_invested,
        "total_gain": round(total_value - total_invested, 2),
        "total_gain_pct": round((total_value / total_invested - 1) * 100, 1) if total_invested > 0 else 0,
        "total_annual_expenses": total_expense,
        "scheme_count": len(holdings),
    }

    # Per-fund breakdown (sorted by value)
    funds = []
    for h in sorted(holdings, key=lambda x: x.current_value, reverse=True):
        pct = (h.current_value / total_value * 100) if total_value else 0
        fund_info = {
            "scheme_name": h.scheme_name,
            "amfi_code": h.amfi_code or None,
            "current_value": h.current_value,
            "invested_value": h.invested_value,
            "gain_pct": round((h.current_value / h.invested_value - 1) * 100, 1) if h.invested_value > 0 else 0,
            "portfolio_pct": round(pct, 1),
            "plan": h.plan,
            "expense_ratio_pct": round(h.expense_ratio * 100, 2),
        }
        if h.xirr:
            fund_info["xirr_pct"] = round(h.xirr * 100, 1)
        flags = []
        if h.plan == "regular":
            flags.append("regular_plan")
        if h.expense_ratio > 0.01:
            flags.append("high_expense_ratio")
        if flags:
            fund_info["flags"] = flags
        funds.append(fund_info)

    overview["funds"] = funds

    # Alerts
    regular_plans = [h for h in holdings if h.plan == "regular"]
    high_expense = [h for h in holdings if h.expense_ratio > 0.01]
    alerts = []
    if regular_plans:
        savings = sum(h.current_value * 0.007 for h in regular_plans)
        alerts.append(
            f"{len(regular_plans)} fund(s) on regular plan — switching to direct could save ~₹{savings:,.0f}/year"
        )
    if high_expense:
        alerts.append(f"{len(high_expense)} fund(s) with expense ratio > 1%")
    if alerts:
        overview["alerts"] = alerts

    return overview


def _build_mf_summary_text(overview: dict, single_holding: dict | None = None) -> str:
    """Build agent_summary text for MF portfolio."""
    lines = []

    if single_holding:
        h = single_holding
        lines.append(f"Fund: {h['scheme_name']}")
        lines.append(f"Value: ₹{h['current_value']:,.0f} (invested ₹{h['invested_value']:,.0f}, gain {h.get('gain_pct', 0):.1f}%)")
        if h.get("xirr"):
            lines.append(f"XIRR: {h['xirr']*100:.1f}%")
        lines.append(f"Plan: {h.get('plan', 'unknown')}, Expense: {h.get('expense_ratio', 0)*100:.2f}%")
        if h.get("amfi_code"):
            lines.append(f"AMFI Code: {h['amfi_code']} (use with mf_analyze for performance metrics)")
    else:
        lines.append(
            f"MF Portfolio: {overview['scheme_count']} schemes, "
            f"₹{overview['total_value']:,.0f} total "
            f"(invested ₹{overview['total_invested']:,.0f}, gain {overview['total_gain_pct']:.1f}%)"
        )
        if overview.get("alerts"):
            for alert in overview["alerts"]:
                lines.append(f"⚠️ {alert}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Generic asset helpers (FD, gold, real estate, etc.)
# ---------------------------------------------------------------------------


def _generic_assets_view(ctx: CallContext, asset_type: str) -> dict:
    """Load and format non-MF assets."""
    assets = load_assets(ctx.user_id, asset_type=asset_type)
    if not assets:
        return _make_error_response(
            "no_data",
            f"No {asset_type} holdings found. Upload a statement or add them via chat.",
        )

    return {
        "agent_summary": f"Found {len(assets)} {asset_type} holding(s).",
        "asset_type": asset_type,
        "count": len(assets),
        "items": assets,
        "ui_component": f"{asset_type}_list",
    }


# ---------------------------------------------------------------------------
# Core implementation
# ---------------------------------------------------------------------------


def _portfolio_view_impl(
    ctx: CallContext,
    asset_type: str,
    match: str | None,
    detail_level: str,
) -> dict:
    """Core implementation — returns user's portfolio data."""

    # --- Mutual Funds ---
    if asset_type == "mf":
        holdings = load_mf_assets(ctx.user_id)
        if not holdings:
            return _make_error_response(
                "no_data",
                "No mutual fund holdings found. Upload a CAS PDF or add holdings via chat.",
            )

        # If match is provided, find specific holding
        if match:
            matched = _find_holding(match, holdings)
            if not matched:
                # List available funds to help
                available = [h.scheme_name for h in holdings[:10]]
                return _make_error_response(
                    "not_found",
                    f"Could not find '{match}' in your portfolio. "
                    f"Available funds: {', '.join(available)}",
                )

            detail = _holding_detail(matched)
            overview = _mf_portfolio_summary(holdings)
            summary = _build_mf_summary_text(overview, single_holding=detail)

            return {
                "agent_summary": summary,
                "mode": "single_holding",
                "holding": detail,
                "portfolio_context": {
                    "total_value": overview["total_value"],
                    "scheme_count": overview["scheme_count"],
                    "holding_pct": round(matched.current_value / overview["total_value"] * 100, 1) if overview["total_value"] else 0,
                },
                "ui_component": "fund_details_card",
            }

        # No match — return full portfolio view
        overview = _mf_portfolio_summary(holdings)
        summary = _build_mf_summary_text(overview)

        result = {
            "agent_summary": summary,
            "mode": "portfolio_overview",
            "portfolio": overview,
            "ui_component": "mf_portfolio_card",
        }

        # In summary mode, omit per-fund transactions
        if detail_level == "summary":
            for fund in result["portfolio"]["funds"]:
                fund.pop("transactions", None)

        return result

    # --- All assets overview ---
    if asset_type == "all":
        sections = {}
        total_value = 0

        # Profile data (personal, income, expenses) — non-investment context
        profile_context = {}
        for ptype in ("personal", "income", "expenses"):
            assets_data = load_assets(ctx.user_id, asset_type=ptype)
            if assets_data:
                profile_context[ptype] = assets_data[0] if len(assets_data) == 1 else assets_data

        # MF
        holdings = load_mf_assets(ctx.user_id)
        if holdings:
            mf_value = sum(h.current_value for h in holdings)
            total_value += mf_value
            sections["mutual_funds"] = {
                "count": len(holdings),
                "total_value": mf_value,
            }

        # Other asset types
        for atype in ("fd", "gold", "real_estate", "insurance", "loan", "epf_ppf", "nps", "esop", "stocks"):
            assets = load_assets(ctx.user_id, asset_type=atype)
            if assets:
                # Try to sum values if available
                type_value = sum(
                    a.get("current_value", 0) or a.get("value", 0) or a.get("amount", 0) or 0
                    for a in assets
                )
                total_value += type_value
                sections[atype] = {
                    "count": len(assets),
                    "total_value": type_value,
                }

        if not sections and not profile_context:
            return _make_error_response(
                "no_data",
                "No portfolio data found. Upload a CAS PDF or add holdings via chat.",
            )

        summary_parts = [f"Portfolio overview: ₹{total_value:,.0f} total across {len(sections)} asset type(s)."]
        for atype, info in sections.items():
            label = atype.replace("_", " ").title()
            summary_parts.append(f"  • {label}: {info['count']} holding(s), ₹{info['total_value']:,.0f}")

        if profile_context:
            summary_parts.append("\nProfile:")
            if "personal" in profile_context:
                p = profile_context["personal"]
                parts = []
                if p.get("name"): parts.append(f"Name: {p['name']}")
                if p.get("age"): parts.append(f"Age: {p['age']}")
                if p.get("occupation"): parts.append(f"Occupation: {p['occupation']}")
                if p.get("location"): parts.append(f"Location: {p['location']}")
                if p.get("marital_status"): parts.append(f"Marital status: {p['marital_status']}")
                if p.get("kids"): parts.append(f"Kids: {p['kids']}")
                if p.get("risk_tolerance"): parts.append(f"Risk tolerance: {p['risk_tolerance']}")
                if parts:
                    summary_parts.append(f"  • Personal: {', '.join(parts)}")
            if "income" in profile_context:
                inc = profile_context["income"]
                if inc.get("monthly_income"):
                    summary_parts.append(f"  • Monthly income: ₹{inc['monthly_income']:,.0f}")
            if "expenses" in profile_context:
                exp = profile_context["expenses"]
                parts = []
                if exp.get("total_monthly_expenses"): parts.append(f"₹{exp['total_monthly_expenses']:,.0f}/mo")
                if exp.get("emis"): parts.append(f"EMIs: ₹{exp['emis']:,.0f}")
                if parts:
                    summary_parts.append(f"  • Expenses: {', '.join(parts)}")

        result = {
            "agent_summary": "\n".join(summary_parts),
            "mode": "all_assets",
            "total_value": total_value,
            "sections": sections,
            "ui_component": "portfolio_overview_card",
        }
        if profile_context:
            result["profile"] = profile_context

        return result

    # --- Other specific asset types ---
    return _generic_assets_view(ctx, asset_type)


# ---------------------------------------------------------------------------
# MCP tool registration
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "View the user's portfolio holdings and financial data. This is the central "
        "tool for accessing the user's OWN stored data across asset classes.\n"
        "\n"
        "ASSET TYPES:\n"
        '• "mf" — Mutual fund holdings: scheme names, values, XIRR, transactions, '
        "plan type, expense ratios, portfolio allocation, alerts.\n"
        '• "fd" — Fixed deposits\n'
        '• "gold" — Gold holdings\n'
        '• "real_estate" — Property holdings\n'
        '• "insurance" — Insurance policies\n'
        '• "loan" — Active loans\n'
        '• "all" — Overview across all asset types with totals\n'
        "\n"
        "USE WHEN:\n"
        "- User asks 'show my portfolio', 'my investments', 'how much do I have'\n"
        "- User asks about a specific holding they own: 'how is my Parag Parikh doing'\n"
        "- User asks for portfolio-level insights: 'am I diversified', 'total value'\n"
        "- User asks about their FDs, gold, real estate, loans\n"
        "\n"
        "DO NOT USE WHEN:\n"
        "- User asks about a fund they DON'T own — use mf_search + mf_analyze\n"
        "- User asks for historical performance/CAGR/risk metrics — use mf_analyze\n"
        "- User wants to save/update profile data — use profile_collect\n"
        "\n"
        "WORKFLOW for 'how is my X fund doing':\n"
        "1. Call portfolio_view(asset_type='mf', match='X') to get holding data\n"
        "2. Use the returned amfi_code with mf_analyze for performance metrics\n"
        "3. Combine both in your response"
    )
)
def portfolio_view(
    user_id: int,
    asset_type: str = "all",
    match: str | None = None,
    detail_level: str = "summary",
) -> dict:
    """View the user's portfolio holdings and financial data.

    Parameters:
    - user_id: The user's ID (from the profile context).
    - asset_type: Which asset class to view. Options: "mf", "fd", "gold",
      "real_estate", "insurance", "loan", "all". Default: "all".
    - match: Optional keyword to filter to a specific holding (e.g., "Parag
      Parikh" to find that fund in the user's MF portfolio). Only applies
      to asset_type="mf" currently.
    - detail_level: "summary" (totals + fund list) or "detailed" (includes
      transactions and full per-fund breakdown). Default: "summary".
    """
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("portfolio_view auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    # Validate asset_type
    valid_types = ("mf", "fd", "gold", "real_estate", "insurance", "loan", "epf_ppf", "nps", "esop", "stocks", "all")
    if asset_type not in valid_types:
        return _make_error_response(
            "validation_error",
            f"Invalid asset_type: '{asset_type}'. Valid: {list(valid_types)}",
        )

    # Validate detail_level
    if detail_level not in ("summary", "detailed"):
        detail_level = "summary"

    try:
        return _portfolio_view_impl(ctx, asset_type, match, detail_level)
    except Exception as exc:
        log.error("Unhandled exception in portfolio_view (user_id=%s): %s", ctx.user_id, str(exc))
        return _make_error_response(
            "tool_error",
            "Internal error in portfolio_view. The operation could not be completed.",
        )
