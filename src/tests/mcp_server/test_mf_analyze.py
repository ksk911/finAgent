"""Unit tests for the mf_analyze MCP tool.

Tests the tool's underlying handler function directly (bypassing FastMCP
transport but exercising the wrapping decorator). Constructs a temp SQLite,
signs a valid envelope, invokes the tool, and asserts the persisted state
in storage matches the design's response shape.

Validates: Requirement 5.3, 5.4, 5.6, 6.2, 6.3, 6.4, 16.3, 16.5
"""

import os
from datetime import date
from unittest.mock import patch, MagicMock

import pytest

from finagent.agent.hmac_envelope import make_envelope
from finagent.models.mf import MFHolding, MFTransaction
from finagent.storage import (
    get_or_create_user,
    reconcile_and_save,
    load_mf_assets,
    save_assets,
)
from finagent.mcp_server.tools.mf_analyze import (
    mf_analyze,
    _mf_analyze_impl,
    _find_holding,
    _compute_details,
    _compute_portfolio_analysis,
    _build_agent_summary,
    VALID_ASPECTS,
)
from finagent.mcp_server.context import CallContext

# The conftest test_db fixture creates user_id=1 (via get_or_create_user).
TEST_USER_ID = 1


@pytest.fixture(autouse=True)
def set_mcp_secret(monkeypatch):
    """Ensure ARTH_MCP_SECRET is set for HMAC envelope operations."""
    monkeypatch.setenv("ARTH_MCP_SECRET", "test-secret-at-least-16-bytes!!")


def _envelope(user_id=TEST_USER_ID, conversation_id=1):
    secret = os.environ["ARTH_MCP_SECRET"].encode()
    return make_envelope(secret, user_id, conversation_id)


def _make_holding(
    name="Parag Parikh Flexi Cap Fund - Direct Plan - Growth",
    folio="TEST-001",
    value=94000,
    invested=90000,
    units=1140,
    nav=83.0,
    amfi="122639",
    plan="direct",
    expense_ratio=0.0063,
    xirr=0.142,
) -> MFHolding:
    """Create a test MFHolding with sensible defaults."""
    return MFHolding(
        scheme_name=name,
        folio=folio,
        amc="PPFAS",
        amfi_code=amfi,
        plan=plan,
        units=units,
        nav=nav,
        current_value=value,
        invested_value=invested,
        expense_ratio=expense_ratio,
        annual_expense=value * expense_ratio,
        xirr=xirr,
        category="Equity - Flexi Cap",
        transactions=[
            MFTransaction(
                date=date(2024, 1, 15),
                description="SIP",
                amount=5000,
                units=60.2,
                type="SIP",
            ),
            MFTransaction(
                date=date(2024, 2, 15),
                description="SIP",
                amount=5000,
                units=58.8,
                type="SIP",
            ),
        ],
    )


def _seed_holdings(user_id=TEST_USER_ID):
    """Seed the test DB with MF holdings for the test user."""
    holdings = [
        _make_holding(),
        _make_holding(
            name="ICICI Prudential Bluechip Fund - Direct Plan - Growth",
            folio="TEST-002",
            value=150000,
            invested=130000,
            amfi="120586",
            plan="direct",
            expense_ratio=0.0089,
            xirr=0.118,
        ),
        _make_holding(
            name="Axis Small Cap Fund - Regular Plan - Growth",
            folio="TEST-003",
            value=80000,
            invested=75000,
            amfi="125354",
            plan="regular",
            expense_ratio=0.018,
            xirr=0.165,
        ),
    ]
    reconcile_and_save(user_id, "mf", holdings)
    return holdings


# ---------------------------------------------------------------------------
# Tests: _find_holding helper
# ---------------------------------------------------------------------------


class TestFindHolding:
    """Tests for the fund matching logic."""

    def test_exact_substring_match(self):
        holdings = [_make_holding(), _make_holding(name="ICICI Bluechip")]
        result = _find_holding("parag parikh", holdings)
        assert result is not None
        assert "Parag Parikh" in result.scheme_name

    def test_case_insensitive(self):
        """_find_holding expects lowercase input (caller lowercases)."""
        holdings = [_make_holding()]
        # The tool lowercases match before calling _find_holding
        result = _find_holding("parag parikh", holdings)
        assert result is not None

    def test_prefix_based_fuzzy_match(self):
        """Prefix-based matching: 'icici prudential' matches 'icici prudential bluechip'."""
        holdings = [_make_holding(name="ICICI Prudential Bluechip Fund - Direct")]
        result = _find_holding("icici prudential", holdings)
        assert result is not None

    def test_no_match_returns_none(self):
        holdings = [_make_holding()]
        result = _find_holding("hdfc balanced advantage", holdings)
        assert result is None

    def test_prefix_match(self):
        holdings = [_make_holding(name="Axis Small Cap Fund - Regular Plan")]
        result = _find_holding("axis small cap", holdings)
        assert result is not None


# ---------------------------------------------------------------------------
# Tests: _compute_details
# ---------------------------------------------------------------------------


class TestComputeDetails:
    """Tests for the details aspect computation."""

    def test_returns_expected_fields(self):
        h = _make_holding()
        details = _compute_details(h)

        assert details["scheme_name"] == h.scheme_name
        assert details["folio"] == h.folio
        assert details["units"] == h.units
        assert details["nav"] == h.nav
        assert details["current_value"] == h.current_value
        assert details["invested_value"] == h.invested_value
        assert details["expense_ratio"] == h.expense_ratio
        assert details["plan"] == "direct"

    def test_includes_transactions(self):
        h = _make_holding()
        details = _compute_details(h)
        assert details["transaction_count"] == 2
        assert len(details["recent_transactions"]) == 2
        assert details["recent_transactions"][0]["type"] == "SIP"

    def test_omits_none_values(self):
        h = _make_holding()
        h.nav_date = ""
        h.morningstar = 0
        details = _compute_details(h)
        # Empty strings and zero values for optional fields should be omitted
        assert "nav_date" not in details
        assert "morningstar" not in details

    def test_includes_xirr_when_present(self):
        h = _make_holding(xirr=0.142)
        details = _compute_details(h)
        assert details["xirr"] == 0.142


# ---------------------------------------------------------------------------
# Tests: _compute_portfolio_analysis
# ---------------------------------------------------------------------------


class TestComputePortfolioAnalysis:
    """Tests for portfolio-level analysis."""

    def test_basic_portfolio_stats(self):
        holdings = [
            _make_holding(value=100000, invested=90000),
            _make_holding(name="Fund B", value=50000, invested=45000),
        ]
        result = _compute_portfolio_analysis(holdings)

        assert result["total_value"] == 150000
        assert result["total_invested"] == 135000
        assert result["total_gain"] == 15000
        assert result["scheme_count"] == 2
        assert len(result["funds"]) == 2

    def test_flags_regular_plans(self):
        holdings = [
            _make_holding(plan="regular", value=100000, invested=90000, expense_ratio=0.018),
        ]
        result = _compute_portfolio_analysis(holdings)
        assert "regular_plan" in result["funds"][0]["flags"]
        assert "high_expense_ratio" in result["funds"][0]["flags"]
        assert any("regular plan" in a for a in result.get("alerts", []))

    def test_flags_high_expense(self):
        holdings = [
            _make_holding(expense_ratio=0.015, value=100000, invested=90000),
        ]
        result = _compute_portfolio_analysis(holdings)
        assert "high_expense_ratio" in result["funds"][0]["flags"]

    def test_sorted_by_value_descending(self):
        holdings = [
            _make_holding(name="Small", value=30000, invested=25000),
            _make_holding(name="Large", value=200000, invested=180000),
        ]
        result = _compute_portfolio_analysis(holdings)
        assert result["funds"][0]["scheme_name"] == "Large"
        assert result["funds"][1]["scheme_name"] == "Small"


# ---------------------------------------------------------------------------
# Tests: mf_analyze tool (full invocation with envelope)
# ---------------------------------------------------------------------------


class TestMfAnalyzeDetails:
    """Test the details aspect via the full tool function."""

    def test_details_for_existing_fund(self):
        _seed_holdings()
        result = mf_analyze(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            match="Parag Parikh",
            aspects=["details"],
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert "agent_summary" in result
        assert "ui_data" in result
        assert result["ui_component"] == "fund_details_card"
        assert result["ui_data"]["scheme_name"] == "Parag Parikh Flexi Cap Fund - Direct Plan - Growth"
        assert "details" in result["ui_data"]

    def test_details_default_aspect(self):
        """When aspects is None, defaults to ['details']."""
        _seed_holdings()
        result = mf_analyze(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            match="ICICI",
            aspects=None,
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert result["ui_component"] == "fund_details_card"
        assert "ICICI" in result["ui_data"]["scheme_name"]

    def test_no_holdings_returns_error(self):
        result = mf_analyze(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            match="Parag Parikh",
        )
        assert result["error"] is True
        assert result["error_type"] == "no_data"
        assert "upload" in result["message"].lower()

    def test_no_match_returns_error(self):
        _seed_holdings()
        result = mf_analyze(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            match="HDFC Balanced Advantage",
        )
        assert result["error"] is True
        assert result["error_type"] == "not_found"
        assert "Available" in result["message"]

    def test_empty_match_returns_error(self):
        _seed_holdings()
        result = mf_analyze(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            match="",
        )
        assert result["error"] is True
        assert result["error_type"] == "validation_error"


class TestMfAnalyzePerformance:
    """Test the performance aspect."""

    def test_performance_with_nav_data(self):
        _seed_holdings()
        # Mock NAV engine to return deterministic data
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.cagr.side_effect = lambda code, years=None: (
                0.142 if years is None else {1: 0.08, 3: 0.12, 5: 0.14, 10: 0.15}.get(years)
            )
            mock_nav.consistency_score.return_value = 78

            result = mf_analyze(
                envelope=_envelope(),
                user_id=TEST_USER_ID,
                match="Parag Parikh",
                aspects=["performance"],
            )

        assert "error" not in result, f"Unexpected error: {result}"
        assert result["ui_component"] == "fund_performance_card"
        perf = result["ui_data"].get("performance")
        assert perf is not None
        assert perf["cagr_1y_pct"] == 8.0
        assert perf["cagr_3y_pct"] == 12.0
        assert perf["cagr_5y_pct"] == 14.0
        assert perf["consistency_score_3y_pct"] == 78

    def test_performance_no_amfi_code(self):
        """Fund without AMFI code can't compute performance."""
        holdings = [_make_holding(amfi="")]
        reconcile_and_save(TEST_USER_ID, "mf", holdings)

        result = mf_analyze(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            match="Parag Parikh",
            aspects=["performance"],
        )
        # Should return an error about missing NAV data
        assert result["error"] is True
        assert "amfi" in result["message"].lower() or "nav" in result["message"].lower()


class TestMfAnalyzeRisk:
    """Test the risk aspect."""

    def test_risk_with_nav_data(self):
        _seed_holdings()
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.volatility.return_value = 0.18
            mock_nav.sharpe_ratio.return_value = 1.2
            mock_nav.max_drawdown.return_value = {
                "drawdown": 35.2,
                "peak_date": "2020-01-20",
                "trough_date": "2020-03-23",
            }

            result = mf_analyze(
                envelope=_envelope(),
                user_id=TEST_USER_ID,
                match="Parag Parikh",
                aspects=["risk"],
            )

        assert "error" not in result, f"Unexpected error: {result}"
        assert result["ui_component"] == "fund_risk_card"
        risk = result["ui_data"].get("risk")
        assert risk is not None
        assert risk["annualized_volatility_pct"] == 18.0
        assert risk["sharpe_ratio"] == 1.2
        assert risk["max_drawdown"]["drawdown"] == 35.2


class TestMfAnalyzeStress:
    """Test the stress aspect."""

    def test_stress_with_crash_data(self):
        _seed_holdings()
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.crash_stress_test.return_value = [
                {"label": "GFC 2008", "drawdown_pct": 52.0, "recovery_months": 18},
                {"label": "COVID 2020", "drawdown_pct": 35.0, "recovery_months": 5},
            ]

            result = mf_analyze(
                envelope=_envelope(),
                user_id=TEST_USER_ID,
                match="Parag Parikh",
                aspects=["stress"],
            )

        assert "error" not in result, f"Unexpected error: {result}"
        assert result["ui_component"] == "fund_stress_card"
        stress = result["ui_data"].get("stress")
        assert stress is not None
        assert len(stress) == 2
        assert stress[0]["label"] == "GFC 2008"
        assert stress[0]["drawdown_pct"] == 52.0


class TestMfAnalyzeSipSim:
    """Test the sip_sim aspect."""

    def test_sip_simulation(self):
        _seed_holdings()
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.sip_simulation.return_value = {
                "monthly_amount": 10000,
                "months": 60,
                "total_invested": 600000,
                "final_value": 850000,
                "xirr_pct": 14.2,
            }

            result = mf_analyze(
                envelope=_envelope(),
                user_id=TEST_USER_ID,
                match="Parag Parikh",
                aspects=["sip_sim"],
            )

        assert "error" not in result, f"Unexpected error: {result}"
        assert result["ui_component"] == "fund_sip_card"
        sip = result["ui_data"].get("sip_sim")
        assert sip is not None
        assert sip["total_invested"] == 600000
        assert sip["final_value"] == 850000

    def test_sip_custom_amount(self):
        _seed_holdings()
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.sip_simulation.return_value = {
                "monthly_amount": 25000,
                "months": 36,
                "total_invested": 900000,
                "final_value": 1100000,
                "xirr_pct": 12.5,
            }

            result = mf_analyze(
                envelope=_envelope(),
                user_id=TEST_USER_ID,
                match="Parag Parikh",
                aspects=["sip_sim"],
                monthly_amount=25000,
                start_year=2022,
            )

        assert "error" not in result, f"Unexpected error: {result}"
        # Verify the custom amount was passed through
        mock_nav.sip_simulation.assert_called_once_with("122639", 25000, 2022)


class TestMfAnalyzeMultipleAspects:
    """Test requesting multiple aspects at once."""

    def test_multiple_aspects_returns_combined_data(self):
        _seed_holdings()
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.cagr.return_value = 0.12
            mock_nav.consistency_score.return_value = 75
            mock_nav.volatility.return_value = 0.16
            mock_nav.sharpe_ratio.return_value = 1.1
            mock_nav.max_drawdown.return_value = None

            result = mf_analyze(
                envelope=_envelope(),
                user_id=TEST_USER_ID,
                match="Parag Parikh",
                aspects=["details", "performance", "risk"],
            )

        assert "error" not in result, f"Unexpected error: {result}"
        # Multiple aspects → generic card
        assert result["ui_component"] == "fund_analysis_card"
        assert "details" in result["ui_data"]
        assert "performance" in result["ui_data"]
        assert "risk" in result["ui_data"]

    def test_invalid_aspect_returns_error(self):
        _seed_holdings()
        result = mf_analyze(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            match="Parag Parikh",
            aspects=["details", "invalid_aspect"],
        )
        assert result["error"] is True
        assert result["error_type"] == "validation_error"
        assert "invalid_aspect" in result["message"]


# ---------------------------------------------------------------------------
# Tests: Response shape validation (design contract)
# ---------------------------------------------------------------------------


class TestResponseShape:
    """Validate that all successful responses match the design's response shape:
    {"agent_summary": str, "ui_data": dict | None, "ui_component": str | None}
    """

    def test_success_response_has_required_keys(self):
        _seed_holdings()
        result = mf_analyze(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            match="Parag Parikh",
            aspects=["details"],
        )
        assert "agent_summary" in result
        assert isinstance(result["agent_summary"], str)
        assert len(result["agent_summary"]) > 0
        assert "ui_data" in result
        assert isinstance(result["ui_data"], dict)
        assert "ui_component" in result
        assert isinstance(result["ui_component"], str)

    def test_error_response_has_required_keys(self):
        result = mf_analyze(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            match="nonexistent",
        )
        assert result["error"] is True
        assert "error_type" in result
        assert "message" in result
        assert isinstance(result["message"], str)

    def test_agent_summary_is_concise_text(self):
        """agent_summary should be a readable text summary, not JSON."""
        _seed_holdings()
        result = mf_analyze(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            match="Parag Parikh",
            aspects=["details"],
        )
        summary = result["agent_summary"]
        assert "Fund:" in summary
        assert "Value:" in summary
        # Should not be raw JSON
        assert not summary.startswith("{")
        assert not summary.startswith("[")


# ---------------------------------------------------------------------------
# Tests: Authentication enforcement
# ---------------------------------------------------------------------------


class TestMfAnalyzeAuth:
    """Test authentication enforcement via HMAC envelope."""

    def test_missing_envelope_returns_auth_error(self):
        _seed_holdings()
        result = mf_analyze(
            envelope=None,
            user_id=TEST_USER_ID,
            match="Parag Parikh",
        )
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_wrong_user_id_returns_auth_error(self):
        _seed_holdings()
        result = mf_analyze(
            envelope=_envelope(user_id=TEST_USER_ID),
            user_id=999,  # mismatch
            match="Parag Parikh",
        )
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_invalid_envelope_signature(self):
        _seed_holdings()
        env = _envelope()
        env["sig"] = "tampered-signature"
        result = mf_analyze(
            envelope=env,
            user_id=TEST_USER_ID,
            match="Parag Parikh",
        )
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_unhandled_exception_returns_tool_error(self):
        """Unhandled exception in tool body produces structured error."""
        _seed_holdings()
        with patch(
            "finagent.mcp_server.tools.mf_analyze._mf_analyze_impl",
            side_effect=RuntimeError("unexpected crash"),
        ):
            result = mf_analyze(
                envelope=_envelope(),
                user_id=TEST_USER_ID,
                match="Parag Parikh",
            )
        assert result["error"] is True
        assert result["error_type"] == "tool_error"
        assert "Internal error" in result["message"]
        # No traceback leaked
        assert "unexpected crash" not in result["message"]


# ---------------------------------------------------------------------------
# Tests: No LLM calls (R16 #3, #5)
# ---------------------------------------------------------------------------


class TestMfAnalyzeNoLLM:
    """Verify the tool does NOT call any LLM."""

    def test_no_llm_import_in_tool(self):
        """The mf_analyze module must not import from finagent.llm."""
        import finagent.mcp_server.tools.mf_analyze as mod

        source = open(mod.__file__).read()
        assert "from finagent.llm" not in source
        assert "import finagent.llm" not in source
        assert "get_provider" not in source
        assert "LLMProvider" not in source

    def test_no_llm_call_during_execution(self):
        """Executing the tool should not trigger any LLM call."""
        _seed_holdings()
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.cagr.return_value = 0.12
            mock_nav.consistency_score.return_value = 75
            mock_nav.volatility.return_value = 0.16
            mock_nav.sharpe_ratio.return_value = 1.1
            mock_nav.max_drawdown.return_value = None
            mock_nav.crash_stress_test.return_value = []
            mock_nav.sip_simulation.return_value = None

            result = mf_analyze(
                envelope=_envelope(),
                user_id=TEST_USER_ID,
                match="Parag Parikh",
                aspects=["details", "performance", "risk", "stress", "sip_sim"],
            )

        assert "error" not in result, f"Unexpected error: {result}"
        # If we got here without any LLM mock needed, the tool is deterministic


# ---------------------------------------------------------------------------
# Tests: Agent summary builder
# ---------------------------------------------------------------------------


class TestBuildAgentSummary:
    """Tests for the summary text builder."""

    def test_includes_fund_name(self):
        summary = _build_agent_summary("Test Fund", {"details": {"current_value": 100000, "invested_value": 90000}})
        assert "Test Fund" in summary

    def test_includes_performance_data(self):
        aspects_data = {
            "performance": {
                "cagr_1y_pct": 8.0,
                "cagr_3y_pct": 12.0,
                "consistency_score_3y_pct": 78,
            }
        }
        summary = _build_agent_summary("Fund X", aspects_data)
        assert "8.0%" in summary
        assert "12.0%" in summary
        assert "78%" in summary

    def test_includes_risk_data(self):
        aspects_data = {
            "risk": {
                "annualized_volatility_pct": 18.0,
                "sharpe_ratio": 1.2,
                "max_drawdown": {
                    "drawdown": 35.2,
                    "peak_date": "2020-01-20",
                    "trough_date": "2020-03-23",
                },
            }
        }
        summary = _build_agent_summary("Fund Y", aspects_data)
        assert "18.0%" in summary
        assert "1.2" in summary
        assert "35.2%" in summary

    def test_includes_stress_data(self):
        aspects_data = {
            "stress": [
                {"label": "COVID 2020", "drawdown_pct": 35.0, "recovery_months": 5},
            ]
        }
        summary = _build_agent_summary("Fund Z", aspects_data)
        assert "COVID 2020" in summary
        assert "35.0%" in summary
        assert "5mo" in summary

    def test_includes_sip_sim_data(self):
        aspects_data = {
            "sip_sim": {
                "monthly_amount": 10000,
                "months": 60,
                "total_invested": 600000,
                "final_value": 850000,
                "xirr_pct": 14.2,
            }
        }
        summary = _build_agent_summary("Fund W", aspects_data)
        assert "600,000" in summary
        assert "850,000" in summary
        assert "14.2%" in summary
