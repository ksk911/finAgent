"""MCP tool: mf_analyze — public mutual fund analysis by AMFI code.

Takes a deterministic AMFI code (scheme code) and computes NAV-based metrics:
CAGR, risk (volatility, Sharpe, max drawdown), crash stress tests, and SIP
simulation. No portfolio awareness — purely public data.

The agent resolves fund names to AMFI codes via mf_search first, then calls
this tool with the resolved code.

Tool body MUST NOT call any LLM (R16 #3, #5). Returns deterministic stats
and a structured agent_summary.

Validates: Requirement 5.3, 5.4, 5.6, 16.3, 16.5
"""

import logging

from finagent.analytics.nav_history import NAVHistoryEngine
from finagent.mcp_server.context import CallContext, resolve_context_from_env, _make_error_response
from finagent.mcp_server.server import mcp

log = logging.getLogger("finagent.mcp_server.tools.mf_analyze")

_nav = NAVHistoryEngine()

# Valid aspect values
VALID_ASPECTS = ("performance", "risk", "stress", "sip_simulation")


# ---------------------------------------------------------------------------
# Aspect handlers — each returns a dict of computed data
# ---------------------------------------------------------------------------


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
# Summary builder
# ---------------------------------------------------------------------------


def _build_agent_summary(scheme_name: str, amfi_code: str, aspects_data: dict) -> str:
    """Build a concise text summary for the agent from computed data."""
    lines = [f"Fund: {scheme_name} (AMFI: {amfi_code})"]

    if "performance" in aspects_data and aspects_data["performance"]:
        p = aspects_data["performance"]
        parts = []
        for key in ["cagr_1y_pct", "cagr_3y_pct", "cagr_5y_pct", "cagr_10y_pct"]:
            if key in p:
                label = key.replace("cagr_", "").replace("_pct", "").upper()
                parts.append(f"{label}: {p[key]}%")
        if parts:
            lines.append(f"CAGR — {', '.join(parts)}")
        if "cagr_inception_pct" in p:
            lines.append(f"Since inception: {p['cagr_inception_pct']}%")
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
        line = (
            f"SIP sim (₹{s['monthly_amount']:,.0f}/mo, {s['months']}mo): "
            f"invested ₹{s['total_invested']:,.0f} → ₹{s['final_value']:,.0f}"
        )
        if s.get("xirr_pct"):
            line += f" (XIRR {s['xirr_pct']}%)"
        lines.append(line)

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Core implementation
# ---------------------------------------------------------------------------


def _mf_analyze_impl(
    ctx: CallContext,
    amfi_code: str,
    scheme_name: str,
    aspects: list[str],
    monthly_amount: float | None,
    start_year: int | None,
) -> dict:
    """Core implementation — deterministic fund analysis by AMFI code."""

    # Validate aspects
    invalid = [a for a in aspects if a not in VALID_ASPECTS]
    if invalid:
        return _make_error_response(
            "validation_error",
            f"Invalid aspects: {invalid}. Valid: {list(VALID_ASPECTS)}",
        )

    ctx.log.info(
        "mf_analyze: amfi_code=%s, scheme=%s, aspects=%s",
        amfi_code, scheme_name, aspects,
    )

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

    if not aspects_data:
        return _make_error_response(
            "no_nav_data",
            f"Could not fetch NAV history for AMFI code {amfi_code}. "
            f"The fund may be too new or the code may be incorrect.",
        )

    # Build summary
    agent_summary = _build_agent_summary(scheme_name, amfi_code, aspects_data)

    # Determine ui_component
    if len(aspects) == 1:
        component_map = {
            "performance": "fund_performance_card",
            "risk": "fund_risk_card",
            "stress": "fund_stress_card",
            "sip_simulation": "fund_sip_card",
        }
        ui_component = component_map.get(aspects[0], "fund_analysis_card")
    else:
        ui_component = "fund_analysis_card"

    ctx.log.info(
        "mf_analyze: complete — amfi=%s, aspects_computed=%s",
        amfi_code, list(aspects_data.keys()),
    )

    return {
        "agent_summary": agent_summary,
        "ui_data": {
            "scheme_name": scheme_name,
            "amfi_code": amfi_code,
            **aspects_data,
        },
        "ui_component": ui_component,
    }


# ---------------------------------------------------------------------------
# MCP tool registration
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Analyze a mutual fund's public performance and risk metrics using its "
        "AMFI code. This tool works with deterministic scheme codes — use mf_search "
        "first to resolve a fund name into an amfi_code.\n"
        "\n"
        "ASPECTS — pass one or more in the aspects array:\n"
        "\n"
        '• "performance" — Historical CAGR returns: 1-year, 3-year, 5-year, 10-year, '
        "and since inception. Also includes 3-year rolling consistency score.\n"
        "  USE WHEN: 'what is the return', 'how has it performed', 'CAGR', "
        "'is it consistent'.\n"
        "\n"
        '• "risk" — Risk metrics: annualized volatility (%), Sharpe ratio, '
        "max drawdown (peak-to-trough % with dates and recovery time).\n"
        "  USE WHEN: 'how risky', 'volatility', 'Sharpe ratio', 'worst drawdown'.\n"
        "\n"
        '• "stress" — Crash stress tests: how the fund performed during GFC (2008), '
        "NBFC/IL&FS crisis (2018), and COVID crash (2020).\n"
        "  USE WHEN: 'how did it do in COVID', 'crash performance', 'stress test'.\n"
        "\n"
        '• "sip_simulation" — Historical SIP simulation: what-if monthly SIP returns. '
        "Use monthly_amount and start_year params to customize.\n"
        "  USE WHEN: 'what if I did SIP', 'SIP returns', '₹5000 monthly since 2015'.\n"
        "\n"
        "WORKFLOW:\n"
        "1. Use mf_search to find the fund and get its amfi_code\n"
        "2. Call mf_analyze with that amfi_code and desired aspects\n"
        "\n"
        "DO NOT USE for portfolio holdings data — use portfolio_view instead.\n"
        "DO NOT pass fund names here — use mf_search to resolve names first."
    )
)
def mf_analyze(
    amfi_code: str,
    scheme_name: str = "",
    user_id: int | None = None,
    aspects: list[str] | None = None,
    monthly_amount: float | None = None,
    start_year: int | None = None,
) -> dict:
    """Analyze a mutual fund's public metrics by AMFI code.

    Parameters:
    - amfi_code: The AMFI scheme code (e.g., "122639" for Parag Parikh Flexi
      Cap). Get this from mf_search or portfolio_view.
    - scheme_name: Human-readable scheme name (for display in summaries).
      Optional but recommended for better agent_summary output.
    - user_id: The user's ID (from the profile context).
    - aspects: List of analysis aspects. Valid values:
        - "performance" — CAGR 1Y/3Y/5Y/10Y/inception + consistency score
        - "risk" — volatility, Sharpe ratio, max drawdown with dates
        - "stress" — crash stress tests (GFC 2008, NBFC 2018, COVID 2020)
        - "sip_simulation" — historical SIP simulation
      Default: ["performance"]. Pass multiple for comprehensive analysis.
    - monthly_amount: Monthly SIP amount for sip_simulation (default ₹10,000).
    - start_year: Start year for SIP simulation (default: fund inception year).
    """
    # Authenticate
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("mf_analyze auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    # Validate amfi_code
    amfi_code = (amfi_code or "").strip()
    if not amfi_code:
        return _make_error_response(
            "validation_error",
            "amfi_code is required. Use mf_search to find the fund's AMFI code first.",
        )

    # Default aspects
    if aspects is None:
        aspects = ["performance"]

    # Default scheme_name
    if not scheme_name:
        scheme_name = f"Fund (AMFI: {amfi_code})"

    try:
        return _mf_analyze_impl(ctx, amfi_code, scheme_name, aspects, monthly_amount, start_year)
    except Exception as exc:
        log.error("Unhandled exception in mf_analyze (user_id=%s): %s", ctx.user_id, str(exc))
        return _make_error_response(
            "tool_error",
            "Internal error in mf_analyze. The operation could not be completed.",
        )
