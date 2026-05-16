"""MCP tool: mf_analyze — consolidated mutual fund analysis.

Consolidates the legacy get_fund_details, fund_performance, fund_risk,
fund_stress_test, fund_sip_simulate actions AND the MFAgent.analyze /
MFAgent.deep_dive LLM-narrated paths into a single deterministic MCP tool.

Supports TWO modes:
1. Portfolio mode — when the user has holdings and the fund is in their portfolio,
   returns portfolio-specific data (invested value, XIRR, transactions) plus
   public NAV-based metrics.
2. General mode — when the user has NO holdings or the fund is NOT in their
   portfolio, searches the AMFI database by name and returns public NAV-based
   metrics (CAGR, risk, stress tests, SIP simulation) without portfolio context.

Parameters:
- match: str — scheme keyword to find the fund (in portfolio or AMFI database).
- aspects: list of analysis aspects to include (default: ["details"]).

Tool body MUST NOT call any LLM (R16 #3, #5). Returns deterministic stats
and a structured agent_summary. Narration for the user is produced by the
ACP agent reading agent_summary, not inside this tool.

Reuses NAVHistoryEngine and the existing fund-matching logic.

Validates: Requirement 5.3, 5.4, 5.6, 16.3, 16.5
"""

import json
import logging
import os
import urllib.parse
import urllib.request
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
VALID_ASPECTS = ("details", "performance", "risk", "stress", "sip_simulation")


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
# AMFI database search (for general/public fund queries)
# ---------------------------------------------------------------------------

_MFDATA_SEARCH_URL = "https://mfdata.in/api/v1/search"
_MFAPI_SEARCH_URL = "https://api.mfapi.in/mf/search"


def _search_amfi_fund(match_kw: str) -> dict | None:
    """Search the AMFI database for a fund by name.

    Returns {"amfi_code": str, "scheme_name": str, ...} or None.
    Prefers direct plans over regular plans.
    """
    # Try mfdata.in search first (richer metadata)
    try:
        url = f"{_MFDATA_SEARCH_URL}?q={urllib.parse.quote(match_kw)}"
        req = urllib.request.Request(url, headers={
            "Accept": "application/json",
            "User-Agent": "Arth/0.1",
        })
        with urllib.request.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read().decode())
            if result.get("status") == "success" and result.get("data"):
                candidates = result["data"]
                # Prefer direct plan
                direct = [c for c in candidates if c.get("plan_type") == "direct"]
                chosen = direct[0] if direct else candidates[0]
                return {
                    "amfi_code": str(chosen.get("amfi_code", "")),
                    "scheme_name": chosen.get("name", chosen.get("scheme_name", match_kw)),
                    "category": chosen.get("category", ""),
                    "plan": chosen.get("plan_type", ""),
                    "amc": chosen.get("amc", ""),
                    "expense_ratio": float(chosen.get("expense_ratio", 0)) / 100,
                }
    except Exception as e:
        _base_log.debug("mfdata.in search failed for '%s': %s", match_kw, e)

    # Fallback: mfapi.in search
    try:
        url = f"{_MFAPI_SEARCH_URL}?q={urllib.parse.quote(match_kw)}"
        req = urllib.request.Request(url, headers={"User-Agent": "Arth/0.1"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
            if data:
                # mfapi.in returns list of {schemeCode, schemeName}
                # Prefer "direct" in name
                direct = [d for d in data if "direct" in d.get("schemeName", "").lower()]
                chosen = direct[0] if direct else data[0]
                return {
                    "amfi_code": str(chosen.get("schemeCode", "")),
                    "scheme_name": chosen.get("schemeName", match_kw),
                    "category": "",
                    "plan": "direct" if "direct" in chosen.get("schemeName", "").lower() else "",
                    "amc": "",
                    "expense_ratio": 0,
                }
    except Exception as e:
        _base_log.debug("mfapi.in search failed for '%s': %s", match_kw, e)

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

    if "sip_simulation" in aspects_data and aspects_data["sip_simulation"]:
        s = aspects_data["sip_simulation"]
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


def _compute_nav_aspects(
    ctx: CallContext,
    amfi_code: str,
    aspects: list[str],
    monthly_amount: float | None,
    start_year: int | None,
) -> dict:
    """Compute NAV-based aspects (performance, risk, stress, sip_simulation).

    Shared between portfolio mode and general mode.
    """
    aspects_data: dict = {}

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

    if "sip_simulation" in aspects:
        try:
            sip = _compute_sip_sim(
                amfi_code,
                monthly_amount=monthly_amount or 10000,
                start_year=start_year,
            )
            if sip:
                aspects_data["sip_simulation"] = sip
            else:
                ctx.log.warning("mf_analyze: _compute_sip_sim returned None for amfi=%s", amfi_code)
        except Exception as exc:
            ctx.log.error("mf_analyze: _compute_sip_sim FAILED for amfi=%s: %s", amfi_code, exc)

    return aspects_data


def _general_mode_analyze(
    ctx: CallContext,
    match_kw: str,
    aspects: list[str],
    monthly_amount: float | None,
    start_year: int | None,
) -> dict:
    """General mode: fund is NOT in user's portfolio — search AMFI database.

    Returns public NAV-based metrics without portfolio-specific data.
    """
    ctx.log.info("mf_analyze: GENERAL mode — searching AMFI database for '%s'", match_kw)

    fund_info = _search_amfi_fund(match_kw)
    if not fund_info or not fund_info.get("amfi_code"):
        return _make_error_response(
            "not_found",
            f"Could not find a mutual fund matching '{match_kw}' in the AMFI database. "
            f"Try a more specific name (e.g., 'Parag Parikh Flexi Cap' instead of 'PPFAS').",
        )

    amfi_code = fund_info["amfi_code"]
    scheme_name = fund_info["scheme_name"]
    ctx.log.info(
        "mf_analyze: GENERAL mode — resolved '%s' → scheme=%s, amfi_code=%s",
        match_kw, scheme_name, amfi_code,
    )

    aspects_data: dict = {}

    # In general mode, "details" returns basic public info (no portfolio-specific data)
    if "details" in aspects:
        details = {
            "scheme_name": scheme_name,
            "amfi_code": amfi_code,
            "category": fund_info.get("category") or None,
            "plan": fund_info.get("plan") or None,
            "amc": fund_info.get("amc") or None,
        }
        er = fund_info.get("expense_ratio", 0)
        if er:
            details["expense_ratio"] = er
        aspects_data["details"] = {k: v for k, v in details.items() if v is not None}

    # Compute NAV-based aspects
    needs_nav = {"performance", "risk", "stress", "sip_simulation"}
    requested_nav_aspects = needs_nav.intersection(aspects)
    if requested_nav_aspects:
        nav_data = _compute_nav_aspects(ctx, amfi_code, aspects, monthly_amount, start_year)
        aspects_data.update(nav_data)

    if not aspects_data:
        return _make_error_response(
            "no_nav_data",
            f"Found {scheme_name} (AMFI: {amfi_code}) but could not fetch NAV history.",
        )

    # Build summary
    agent_summary = _build_agent_summary(scheme_name, aspects_data)
    # Prepend a note that this is general/public data
    agent_summary = f"[General lookup — not from user's portfolio]\n{agent_summary}"

    # Determine ui_component
    if len(aspects) == 1:
        component_map = {
            "details": "fund_details_card",
            "performance": "fund_performance_card",
            "risk": "fund_risk_card",
            "stress": "fund_stress_card",
            "sip_simulation": "fund_sip_card",
        }
        ui_component = component_map.get(aspects[0], "fund_analysis_card")
    else:
        ui_component = "fund_analysis_card"

    ctx.log.info(
        "mf_analyze: GENERAL mode complete — scheme=%s, aspects_computed=%s",
        scheme_name, list(aspects_data.keys()),
    )

    return {
        "agent_summary": agent_summary,
        "mode": "general",
        "ui_data": {
            "scheme_name": scheme_name,
            "amfi_code": amfi_code,
            **aspects_data,
        },
        "ui_component": ui_component,
    }


def _mf_analyze_impl(
    ctx: CallContext,
    match: str,
    aspects: list[str],
    monthly_amount: float | None,
    start_year: int | None,
) -> dict:
    """Core implementation — deterministic fund analysis.

    Strategy:
    1. Try to find the fund in the user's portfolio (portfolio mode).
    2. If user has no holdings OR fund not found in portfolio, fall back to
       general mode (AMFI database search + public NAV data).
    """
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

    # --- Attempt portfolio mode ---
    holdings = load_mf_assets(ctx.user_id)

    if not holdings:
        # No portfolio — go straight to general mode
        ctx.log.info("mf_analyze: no holdings for user_id=%s, using general mode", ctx.user_id)
        return _general_mode_analyze(ctx, match_kw, aspects, monthly_amount, start_year)

    ctx.log.info("mf_analyze: loaded %d holdings for user_id=%s", len(holdings), ctx.user_id)

    # Find the matching fund in portfolio
    matched = _find_holding(match_kw, holdings)
    if not matched:
        # Fund not in portfolio — fall back to general mode
        ctx.log.info(
            "mf_analyze: '%s' not found in %d holdings, falling back to general mode",
            match_kw, len(holdings),
        )
        return _general_mode_analyze(ctx, match_kw, aspects, monthly_amount, start_year)

    # --- Portfolio mode: fund found in user's holdings ---
    scheme_name = matched.scheme_name
    amfi_code = matched.amfi_code
    ctx.log.info(
        "mf_analyze: PORTFOLIO mode — matched '%s' → scheme=%s, amfi_code=%s",
        match_kw, scheme_name, amfi_code or "NONE",
    )
    aspects_data: dict = {}

    # Compute each requested aspect
    if "details" in aspects:
        aspects_data["details"] = _compute_details(matched)

    # Performance, risk, stress, sip_simulation all require amfi_code
    needs_nav = {"performance", "risk", "stress", "sip_simulation"}
    requested_nav_aspects = needs_nav.intersection(aspects)

    if requested_nav_aspects and not amfi_code:
        # Can still return details but warn about missing NAV data
        if "details" not in aspects:
            return _make_error_response(
                "no_nav_data",
                f"No AMFI code for {scheme_name} — historical analysis unavailable.",
            )
        # Partial result: details only, with a note
        aspects_data["_note"] = f"No AMFI code for {scheme_name}; historical analysis (performance/risk/stress/sip_simulation) unavailable."
    elif requested_nav_aspects and amfi_code:
        nav_data = _compute_nav_aspects(ctx, amfi_code, aspects, monthly_amount, start_year)
        aspects_data.update(nav_data)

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
            "sip_simulation": "fund_sip_card",
        }
        ui_component = component_map.get(aspects[0], "fund_analysis_card")
    else:
        ui_component = "fund_analysis_card"

    ctx.log.info(
        "mf_analyze: PORTFOLIO mode complete — scheme=%s, aspects=%s, aspects_computed=%s",
        scheme_name,
        aspects,
        list(aspects_data.keys()),
    )

    return {
        "agent_summary": agent_summary,
        "mode": "portfolio",
        "ui_data": ui_data,
        "ui_component": ui_component,
    }


# ---------------------------------------------------------------------------
# MCP tool registration
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Analyze any mutual fund — works in two modes:\n"
        "\n"
        "1. PORTFOLIO MODE: If the user has uploaded holdings and the fund is in "
        "their portfolio, returns portfolio-specific data (invested value, current "
        "value, XIRR, transactions) PLUS public NAV-based metrics.\n"
        "\n"
        "2. GENERAL MODE: If the user has NO portfolio OR the fund is NOT in their "
        "holdings, searches the AMFI database by name and returns public NAV-based "
        "metrics. No portfolio upload required.\n"
        "\n"
        "ASPECTS — pass one or more of these strings in the aspects array:\n"
        "\n"
        '• "details" — Fund identity and current state. Portfolio mode: scheme name, '
        "folio, AMC, plan (direct/regular), category, units, NAV, current value, "
        "invested value, XIRR, expense ratio, day change, Morningstar rating, AUM, "
        "risk label, last 10 transactions. General mode: scheme name, AMFI code, "
        "category, plan, AMC, expense ratio.\n"
        "  USE WHEN: user asks 'tell me about this fund', 'show my holding details', "
        "'what is the expense ratio'.\n"
        "\n"
        '• "performance" — Historical CAGR returns: 1-year, 3-year, 5-year, 10-year, '
        "and since inception. Also includes 3-year rolling consistency score "
        "(% of rolling 3Y windows with positive returns).\n"
        "  USE WHEN: user asks 'what is the return', 'how has it performed', "
        "'1 year return', '5 year CAGR', 'is it consistent'.\n"
        "\n"
        '• "risk" — Risk metrics: annualized volatility (%), Sharpe ratio, '
        "max drawdown (peak-to-trough % with dates and recovery time).\n"
        "  USE WHEN: user asks 'how risky is this fund', 'volatility', 'Sharpe ratio', "
        "'worst drawdown', 'is it safe'.\n"
        "\n"
        '• "stress" — Crash stress tests: how the fund performed during GFC (2008), '
        "NBFC/IL&FS crisis (2018), and COVID crash (2020). Returns drawdown %, "
        "peak/trough dates and NAVs, and recovery time in months.\n"
        "  USE WHEN: user asks 'how did it do in COVID', 'crash performance', "
        "'what happened in 2008', 'stress test'.\n"
        "\n"
        '• "sip_simulation" — Historical SIP simulation: what-if monthly SIP returns from '
        "fund inception (or start_year). Returns total invested, final value, "
        "absolute gain, and XIRR. Use monthly_amount param to set SIP amount "
        "(default ₹10,000) and start_year to set start date.\n"
        "  USE WHEN: user asks 'what if I did SIP', 'SIP returns', "
        "'₹5000 monthly since 2015', 'lumpsum vs SIP'.\n"
        "\n"
        "CHOOSING ASPECTS:\n"
        '- Return/CAGR questions → ["performance"]\n'
        '- Risk/safety questions → ["risk"]\n'
        '- Crash/stress questions → ["stress"]\n'
        '- SIP what-if questions → ["sip_simulation"]\n'
        '- General fund info → ["details"]\n'
        '- Comprehensive analysis → ["details", "performance", "risk"]\n'
        '- Full deep dive → ["details", "performance", "risk", "stress", "sip_simulation"]\n'
        "\n"
        "Do NOT refuse or ask the user to upload a PDF when they ask about a "
        "specific fund's public performance. This tool handles it automatically.\n"
        "\n"
        "Do NOT use this tool for general portfolio overview questions — that "
        "information is already in the user's profile context."
    )
)
def mf_analyze(
    match: str,
    user_id: int | None = None,
    aspects: list[str] | None = None,
    monthly_amount: float | None = None,
    start_year: int | None = None,
) -> dict:
    """Analyze any mutual fund — portfolio-specific or general public data.

    Parameters:
    - match: Fund name keyword to search (e.g. "Parag Parikh", "ICICI Small Cap",
      "Axis Bluechip"). Searches user's portfolio first, then AMFI database.
    - user_id: The user's ID (from the profile context). Optional — auto-resolved
      from environment if not provided.
    - aspects: List of analysis aspects. Valid values:
        - "details" — fund identity + current state (value, transactions in portfolio mode)
        - "performance" — CAGR 1Y/3Y/5Y/10Y/inception + consistency score
        - "risk" — volatility, Sharpe ratio, max drawdown with dates
        - "stress" — crash stress tests (GFC 2008, NBFC 2018, COVID 2020)
        - "sip_simulation" — historical SIP simulation (uses monthly_amount and start_year)
      Default: ["details"]. Pass ["performance"] for return questions.
    - monthly_amount: Monthly SIP amount for sip_simulation (default ₹10,000).
    - start_year: Start year for SIP simulation (default: fund inception year).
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
