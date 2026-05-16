"""MCP tool: mf_analyze — consolidated mutual fund analysis.

Consolidates the legacy get_fund_details, fund_performance, fund_risk,
fund_stress_test, fund_sip_simulate actions AND the MFAgent.analyze /
MFAgent.deep_dive LLM-narrated paths into a single deterministic MCP tool.

Parameters:
- match: str — scheme keyword to find the fund in the user's holdings.
- aspects: list of analysis aspects to include (default: ["details"]).

Tool body MUST NOT call any LLM (R16 #3, #5). Returns deterministic stats
and a structured agent_summary. Narration for the user is produced by the
ACP agent reading agent_summary, not inside this tool.

Reuses NAVHistoryEngine and the existing fund-matching logic.

Validates: Requirement 5.3, 5.4, 5.6, 16.3, 16.5
"""

import logging
import os
from difflib import SequenceMatcher
from typing import Literal

from finagent.analytics.nav_history import NAVHistoryEngine
from finagent.mcp_server.context import CallContext, resolve_context_from_env, _make_error_response
from finagent.mcp_server.server import mcp
from finagent.storage import load_mf_assets

log = logging.getLogger("finagent.mcp_server.tools.mf_analyze")
_base_log = logging.getLogger("finagent.mcp_server.tools.mf_analyze")

_nav = NAVHistoryEngine()

# Valid aspect values
VALID_ASPECTS = ("details", "performance", "risk", "stress", "sip_sim")


# ---------------------------------------------------------------------------
# Fund matching (lifted from actions/get_fund_details.py and fund_risk.py)
# ---------------------------------------------------------------------------


def _find_holding(match_kw: str, holdings: list):
    """Find a holding by substring match, then fuzzy fallback.

    Returns the matched holding or None.
    """
    # Exact substring match first
    matched = next((h for h in holdings if match_kw in h.scheme_name.lower()), None)
    if matched:
        return matched

    # Fuzzy fallback
    kw = match_kw.split(" - ")[0].strip()
    for h in holdings:
        sn = h.scheme_name.lower().split(" - ")[0].strip()
        if sn.startswith(kw) or kw.startswith(sn):
            return h
        if SequenceMatcher(None, sn, kw).ratio() > 0.7:
            return h

    return None


# ---------------------------------------------------------------------------
# Aspect handlers — each returns a dict of computed data
# ---------------------------------------------------------------------------


def _compute_details(holding) -> dict:
    """Fund details: basic info, transactions, current state."""
    detail = {
        "scheme_name": holding.scheme_name,
        "folio": holding.folio or None,
        "amc": holding.amc or None,
        "plan": holding.plan or None,
        "category": getattr(holding, "category", None) or None,
        "units": holding.units,
        "nav": holding.nav,
        "current_value": holding.current_value,
        "invested_value": holding.invested_value,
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


def _compute_performance(amfi_code: str) -> dict | None:
    """CAGR across periods + consistency score."""
    data = {}

    cagr_inception = _nav.cagr(amfi_code)
    if cagr_inception is not None:
        data["cagr_inception_pct"] = round(cagr_inception * 100, 1)

    for years in [1, 3, 5, 10]:
        val = _nav.cagr(amfi_code, years)
        if val is not None:
            data[f"cagr_{years}y_pct"] = round(val * 100, 1)

    cs = _nav.consistency_score(amfi_code)
    if cs is not None:
        data["consistency_score_3y_pct"] = cs

    return data if data else None


def _compute_risk(amfi_code: str) -> dict | None:
    """Volatility, max drawdown, Sharpe ratio."""
    data = {}

    vol = _nav.volatility(amfi_code)
    if vol is not None:
        data["annualized_volatility_pct"] = round(vol * 100, 1)

    sharpe = _nav.sharpe_ratio(amfi_code)
    if sharpe is not None:
        data["sharpe_ratio"] = sharpe

    dd = _nav.max_drawdown(amfi_code)
    if dd:
        data["max_drawdown"] = dd

    return data if data else None


def _compute_stress(amfi_code: str) -> list[dict] | None:
    """Crash stress test — GFC, NBFC, COVID drawdown and recovery."""
    crashes = _nav.crash_stress_test(amfi_code)
    return crashes if crashes else None


def _compute_sip_sim(amfi_code: str, monthly_amount: float = 10000, start_year: int | None = None) -> dict | None:
    """SIP simulation — historical what-if returns."""
    sip = _nav.sip_simulation(amfi_code, monthly_amount, start_year)
    return sip if sip else None


# ---------------------------------------------------------------------------
# Portfolio-level analysis (from MFAgent._compute_analysis)
# ---------------------------------------------------------------------------


def _compute_portfolio_analysis(holdings: list) -> dict:
    """Deterministic portfolio-level computation — no LLM needed.

    Produces an overview of the entire MF portfolio when no specific fund
    is matched (or as supplementary context).
    """
    total_value = sum(h.current_value for h in holdings)
    total_invested = sum(h.invested_value for h in holdings)
    total_expense = sum(h.annual_expense for h in holdings)

    overview = {
        "total_value": total_value,
        "total_invested": total_invested,
        "total_gain": total_value - total_invested,
        "total_gain_pct": round((total_value / total_invested - 1) * 100, 1) if total_invested > 0 else 0,
        "total_annual_expenses": total_expense,
        "scheme_count": len(holdings),
    }

    # Per-fund breakdown
    funds = []
    for h in sorted(holdings, key=lambda x: x.current_value, reverse=True):
        pct = (h.current_value / total_value * 100) if total_value else 0
        fund_info = {
            "scheme_name": h.scheme_name,
            "current_value": h.current_value,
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

    # Aggregate flags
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


# ---------------------------------------------------------------------------
# Summary builder
# ---------------------------------------------------------------------------


def _build_agent_summary(scheme_name: str, aspects_data: dict) -> str:
    """Build a concise text summary for the agent from computed data.

    The agent reads this to formulate its response to the user.
    """
    lines = [f"Fund: {scheme_name}"]

    if "details" in aspects_data:
        d = aspects_data["details"]
        lines.append(f"Value: ₹{d.get('current_value', 0):,.0f} (invested ₹{d.get('invested_value', 0):,.0f})")
        if d.get("xirr"):
            lines.append(f"XIRR: {d['xirr']*100:.1f}%")
        lines.append(f"Plan: {d.get('plan', 'unknown')}, Expense: {d.get('expense_ratio', 0)*100:.2f}%")

    if "performance" in aspects_data and aspects_data["performance"]:
        p = aspects_data["performance"]
        parts = []
        for key in ["cagr_1y_pct", "cagr_3y_pct", "cagr_5y_pct", "cagr_10y_pct"]:
            if key in p:
                label = key.replace("cagr_", "").replace("_pct", "").upper()
                parts.append(f"{label}: {p[key]}%")
        if parts:
            lines.append(f"CAGR — {', '.join(parts)}")
        if "consistency_score_3y_pct" in p:
            lines.append(f"Consistency (3Y rolling positive): {p['consistency_score_3y_pct']}%")

    if "risk" in aspects_data and aspects_data["risk"]:
        r = aspects_data["risk"]
        if "annualized_volatility_pct" in r:
            lines.append(f"Volatility: {r['annualized_volatility_pct']}%")
        if "sharpe_ratio" in r:
            lines.append(f"Sharpe: {r['sharpe_ratio']}")
        dd = r.get("max_drawdown")
        if dd:
            lines.append(f"Max drawdown: -{dd['drawdown']}% ({dd['peak_date']} → {dd['trough_date']})")

    if "stress" in aspects_data and aspects_data["stress"]:
        crash_parts = []
        for c in aspects_data["stress"]:
            rec = f", recovered {c['recovery_months']}mo" if c.get("recovery_months") else ""
            crash_parts.append(f"{c['label']}: -{c['drawdown_pct']}%{rec}")
        lines.append(f"Stress tests — {'; '.join(crash_parts)}")

    if "sip_sim" in aspects_data and aspects_data["sip_sim"]:
        s = aspects_data["sip_sim"]
        lines.append(
            f"SIP sim (₹{s['monthly_amount']:,.0f}/mo, {s['months']}mo): "
            f"invested ₹{s['total_invested']:,.0f} → ₹{s['final_value']:,.0f}"
        )
        if s.get("xirr_pct"):
            lines[-1] += f" (XIRR {s['xirr_pct']}%)"

    return "\n".join(lines)


def _build_portfolio_summary(portfolio_data: dict) -> str:
    """Build a concise portfolio-level summary for the agent."""
    lines = [
        f"Portfolio: {portfolio_data['scheme_count']} schemes, "
        f"₹{portfolio_data['total_value']:,.0f} total "
        f"(gain {portfolio_data['total_gain_pct']}%)"
    ]
    if portfolio_data.get("alerts"):
        for alert in portfolio_data["alerts"]:
            lines.append(f"⚠️ {alert}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Core implementation
# ---------------------------------------------------------------------------


def _mf_analyze_impl(
    ctx: CallContext,
    match: str,
    aspects: list[str],
    monthly_amount: float | None,
    start_year: int | None,
) -> dict:
    """Core implementation — deterministic fund analysis."""
    match_kw = match.strip().lower()
    if not match_kw:
        return _make_error_response("validation_error", "Please specify which fund to analyze (match parameter).")

    # Validate aspects
    invalid = [a for a in aspects if a not in VALID_ASPECTS]
    if invalid:
        return _make_error_response(
            "validation_error",
            f"Invalid aspects: {invalid}. Valid: {list(VALID_ASPECTS)}",
        )

    holdings = load_mf_assets(ctx.user_id)
    if not holdings:
        ctx.log.warning("mf_analyze: no holdings found for user_id=%s", ctx.user_id)
        return _make_error_response(
            "no_data",
            "No mutual fund holdings found. Please upload a CAMS/KFintech PDF first.",
        )

    ctx.log.info("mf_analyze: loaded %d holdings for user_id=%s", len(holdings), ctx.user_id)

    # Find the matching fund
    matched = _find_holding(match_kw, holdings)
    if not matched:
        names = ", ".join(h.scheme_name for h in holdings[:5])
        ctx.log.warning(
            "mf_analyze: no fund matching '%s' in %d holdings. Available: %s",
            match, len(holdings), names,
        )
        return _make_error_response(
            "not_found",
            f"No fund matching '{match}'. Available: {names}",
        )

    scheme_name = matched.scheme_name
    amfi_code = matched.amfi_code
    ctx.log.info(
        "mf_analyze: matched '%s' → scheme=%s, amfi_code=%s",
        match_kw, scheme_name, amfi_code or "NONE",
    )
    aspects_data: dict = {}

    # Compute each requested aspect
    if "details" in aspects:
        aspects_data["details"] = _compute_details(matched)

    # Performance, risk, stress, sip_sim all require amfi_code
    needs_nav = {"performance", "risk", "stress", "sip_sim"}
    requested_nav_aspects = needs_nav.intersection(aspects)

    if requested_nav_aspects and not amfi_code:
        # Can still return details but warn about missing NAV data
        if "details" not in aspects:
            return _make_error_response(
                "no_nav_data",
                f"No AMFI code for {scheme_name} — historical analysis unavailable.",
            )
        # Partial result: details only, with a note
        aspects_data["_note"] = f"No AMFI code for {scheme_name}; historical analysis (performance/risk/stress/sip_sim) unavailable."
    elif requested_nav_aspects and amfi_code:
        if "performance" in aspects:
            try:
                perf = _compute_performance(amfi_code)
                if perf:
                    aspects_data["performance"] = perf
                else:
                    ctx.log.warning("mf_analyze: _compute_performance returned None for amfi=%s", amfi_code)
            except Exception as exc:
                ctx.log.error("mf_analyze: _compute_performance FAILED for amfi=%s: %s", amfi_code, exc)

        if "risk" in aspects:
            try:
                risk = _compute_risk(amfi_code)
                if risk:
                    aspects_data["risk"] = risk
                else:
                    ctx.log.warning("mf_analyze: _compute_risk returned None for amfi=%s", amfi_code)
            except Exception as exc:
                ctx.log.error("mf_analyze: _compute_risk FAILED for amfi=%s: %s", amfi_code, exc)

        if "stress" in aspects:
            try:
                stress = _compute_stress(amfi_code)
                if stress:
                    aspects_data["stress"] = stress
                else:
                    ctx.log.warning("mf_analyze: _compute_stress returned None for amfi=%s", amfi_code)
            except Exception as exc:
                ctx.log.error("mf_analyze: _compute_stress FAILED for amfi=%s: %s", amfi_code, exc)

        if "sip_sim" in aspects:
            try:
                sip = _compute_sip_sim(
                    amfi_code,
                    monthly_amount=monthly_amount or 10000,
                    start_year=start_year,
                )
                if sip:
                    aspects_data["sip_sim"] = sip
                else:
                    ctx.log.warning("mf_analyze: _compute_sip_sim returned None for amfi=%s", amfi_code)
            except Exception as exc:
                ctx.log.error("mf_analyze: _compute_sip_sim FAILED for amfi=%s: %s", amfi_code, exc)

    # Build the agent summary
    agent_summary = _build_agent_summary(scheme_name, aspects_data)

    # Build ui_data (the full structured data for the browser)
    ui_data = {
        "scheme_name": scheme_name,
        "amfi_code": amfi_code or None,
        **aspects_data,
    }

    # Determine ui_component based on aspects
    if len(aspects) == 1:
        component_map = {
            "details": "fund_details_card",
            "performance": "fund_performance_card",
            "risk": "fund_risk_card",
            "stress": "fund_stress_card",
            "sip_sim": "fund_sip_card",
        }
        ui_component = component_map.get(aspects[0], "fund_analysis_card")
    else:
        ui_component = "fund_analysis_card"

    ctx.log.info(
        "mf_analyze: scheme=%s, aspects=%s, aspects_computed=%s",
        scheme_name,
        aspects,
        list(aspects_data.keys()),
    )

    return {
        "agent_summary": agent_summary,
        "ui_data": ui_data,
        "ui_component": ui_component,
    }


# ---------------------------------------------------------------------------
# MCP tool registration
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Analyze a mutual fund from the user's portfolio. Returns deterministic "
        "stats including fund details, historical performance (CAGR), risk metrics "
        "(volatility, Sharpe, max drawdown), crash stress tests, and SIP simulation. "
        "Use this tool when the user asks about a specific fund's performance, risk, "
        "how it did in a crash, or what-if SIP returns. Do NOT use this tool for "
        "general portfolio overview questions — that information is already in the "
        "user's profile context. Only call this when the user names a specific fund "
        "or asks for detailed analysis that requires historical NAV data."
    )
)
def mf_analyze(
    match: str,
    user_id: int | None = None,
    aspects: list[str] | None = None,
    monthly_amount: float | None = None,
    start_year: int | None = None,
) -> dict:
    """Analyze a mutual fund from the user's portfolio.

    Parameters:
    - match: Fund name keyword to search in the user's holdings (e.g. "Parag
      Parikh", "ICICI Small Cap", "Axis Bluechip"). Matches by substring first,
      then fuzzy matching.
    - user_id: The user's ID (from the profile context). Optional — auto-resolved
      from environment if not provided.
    - aspects: Which analysis aspects to include. One or more of:
        - "details" — basic fund info, current value, transactions
        - "performance" — CAGR (1/3/5/10Y, inception), consistency score
        - "risk" — volatility, Sharpe ratio, max drawdown
        - "stress" — crash stress tests (GFC, NBFC, COVID)
        - "sip_sim" — historical SIP simulation
      Default: ["details"]. Use multiple for a comprehensive view.
    - monthly_amount: Monthly SIP amount for sip_sim aspect (default ₹10,000).
    - start_year: Year to start SIP simulation from (default: fund inception).
    """
    # Authenticate — user_id from param or env
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        _base_log.warning("mf_analyze auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    # Default aspects
    if aspects is None:
        aspects = ["details"]

    # Execute tool body with error handling
    try:
        return _mf_analyze_impl(ctx, match, aspects, monthly_amount, start_year)
    except Exception as exc:
        _base_log.error(
            "Unhandled exception in mf_analyze (user_id=%s): %s",
            ctx.user_id,
            str(exc),
        )
        return _make_error_response(
            "tool_error",
            "Internal error in mf_analyze. The operation could not be completed.",
        )
