"""Unit tests for the mf_analyze MCP tool (refactored).

Tests the tool's public fund analysis by AMFI code. The tool no longer does
fuzzy matching or portfolio lookups — it takes a deterministic amfi_code and
computes NAV-based metrics.

Validates: Requirement 5.3, 5.4, 5.6, 6.2, 6.3, 6.4, 16.3, 16.5
"""

from unittest.mock import patch

import pytest

from finagent.mcp_server.tools.mf_analyze import (
    mf_analyze,
    _mf_analyze_impl,
    _build_agent_summary,
    VALID_ASPECTS,
)
from finagent.mcp_server.context import CallContext

TEST_USER_ID = 1
TEST_AMFI_CODE = "122639"
TEST_SCHEME_NAME = "Parag Parikh Flexi Cap Fund - Direct Plan - Growth"


# ---------------------------------------------------------------------------
# Tests: mf_analyze tool (full invocation)
# ---------------------------------------------------------------------------


class TestMfAnalyzePerformance:
    """Test the performance aspect."""

    def test_performance_with_nav_data(self):
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.cagr.side_effect = lambda code, years=None: (
                0.142 if years is None else {1: 0.08, 3: 0.12, 5: 0.14, 10: 0.15}.get(years)
            )
            mock_nav.consistency_score.return_value = 78

            result = mf_analyze(
                amfi_code=TEST_AMFI_CODE,
                scheme_name=TEST_SCHEME_NAME,
                user_id=TEST_USER_ID,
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

    def test_default_aspects_is_performance(self):
        """When aspects is None, defaults to ['performance']."""
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.cagr.return_value = 0.10
            mock_nav.consistency_score.return_value = 70

            result = mf_analyze(
                amfi_code=TEST_AMFI_CODE,
                scheme_name=TEST_SCHEME_NAME,
                user_id=TEST_USER_ID,
            )

        assert "error" not in result, f"Unexpected error: {result}"
        assert result["ui_component"] == "fund_performance_card"
        assert "performance" in result["ui_data"]


class TestMfAnalyzeRisk:
    """Test the risk aspect."""

    def test_risk_with_nav_data(self):
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.volatility.return_value = 0.18
            mock_nav.sharpe_ratio.return_value = 1.2
            mock_nav.max_drawdown.return_value = {
                "drawdown": 35.2,
                "peak_date": "2020-01-20",
                "trough_date": "2020-03-23",
            }

            result = mf_analyze(
                amfi_code=TEST_AMFI_CODE,
                scheme_name=TEST_SCHEME_NAME,
                user_id=TEST_USER_ID,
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
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.crash_stress_test.return_value = [
                {"label": "GFC 2008", "drawdown_pct": 52.0, "recovery_months": 18},
                {"label": "COVID 2020", "drawdown_pct": 35.0, "recovery_months": 5},
            ]

            result = mf_analyze(
                amfi_code=TEST_AMFI_CODE,
                scheme_name=TEST_SCHEME_NAME,
                user_id=TEST_USER_ID,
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
    """Test the sip_simulation aspect."""

    def test_sip_simulation(self):
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.sip_simulation.return_value = {
                "monthly_amount": 10000,
                "months": 60,
                "total_invested": 600000,
                "final_value": 850000,
                "xirr_pct": 14.2,
            }

            result = mf_analyze(
                amfi_code=TEST_AMFI_CODE,
                scheme_name=TEST_SCHEME_NAME,
                user_id=TEST_USER_ID,
                aspects=["sip_simulation"],
            )

        assert "error" not in result, f"Unexpected error: {result}"
        assert result["ui_component"] == "fund_sip_card"
        sip = result["ui_data"].get("sip_simulation")
        assert sip is not None
        assert sip["total_invested"] == 600000
        assert sip["final_value"] == 850000

    def test_sip_custom_amount(self):
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.sip_simulation.return_value = {
                "monthly_amount": 25000,
                "months": 36,
                "total_invested": 900000,
                "final_value": 1100000,
                "xirr_pct": 12.5,
            }

            result = mf_analyze(
                amfi_code=TEST_AMFI_CODE,
                scheme_name=TEST_SCHEME_NAME,
                user_id=TEST_USER_ID,
                aspects=["sip_simulation"],
                monthly_amount=25000,
                start_year=2022,
            )

        assert "error" not in result, f"Unexpected error: {result}"
        mock_nav.sip_simulation.assert_called_once_with(TEST_AMFI_CODE, 25000, 2022)


class TestMfAnalyzeMultipleAspects:
    """Test requesting multiple aspects at once."""

    def test_multiple_aspects_returns_combined_data(self):
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.cagr.return_value = 0.12
            mock_nav.consistency_score.return_value = 75
            mock_nav.volatility.return_value = 0.16
            mock_nav.sharpe_ratio.return_value = 1.1
            mock_nav.max_drawdown.return_value = None

            result = mf_analyze(
                amfi_code=TEST_AMFI_CODE,
                scheme_name=TEST_SCHEME_NAME,
                user_id=TEST_USER_ID,
                aspects=["performance", "risk"],
            )

        assert "error" not in result, f"Unexpected error: {result}"
        assert result["ui_component"] == "fund_analysis_card"
        assert "performance" in result["ui_data"]
        assert "risk" in result["ui_data"]

    def test_invalid_aspect_returns_error(self):
        result = mf_analyze(
            amfi_code=TEST_AMFI_CODE,
            scheme_name=TEST_SCHEME_NAME,
            user_id=TEST_USER_ID,
            aspects=["invalid_aspect"],
        )
        assert result["error"] is True
        assert result["error_type"] == "validation_error"
        assert "invalid_aspect" in result["message"]


# ---------------------------------------------------------------------------
# Tests: Validation
# ---------------------------------------------------------------------------


class TestMfAnalyzeValidation:
    """Test input validation."""

    def test_empty_amfi_code_returns_error(self):
        result = mf_analyze(
            amfi_code="",
            user_id=TEST_USER_ID,
        )
        assert result["error"] is True
        assert result["error_type"] == "validation_error"
        assert "amfi_code" in result["message"]

    def test_no_nav_data_returns_error(self):
        """When NAV engine returns nothing for all aspects."""
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.cagr.return_value = None
            mock_nav.consistency_score.return_value = None

            result = mf_analyze(
                amfi_code="999999",
                scheme_name="Nonexistent Fund",
                user_id=TEST_USER_ID,
                aspects=["performance"],
            )

        assert result["error"] is True
        assert result["error_type"] == "no_nav_data"


# ---------------------------------------------------------------------------
# Tests: Response shape validation
# ---------------------------------------------------------------------------


class TestResponseShape:
    """Validate response structure."""

    def test_success_response_has_required_keys(self):
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.cagr.return_value = 0.12
            mock_nav.consistency_score.return_value = 75

            result = mf_analyze(
                amfi_code=TEST_AMFI_CODE,
                scheme_name=TEST_SCHEME_NAME,
                user_id=TEST_USER_ID,
                aspects=["performance"],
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
            amfi_code="",
            user_id=TEST_USER_ID,
        )
        assert result["error"] is True
        assert "error_type" in result
        assert "message" in result

    def test_ui_data_includes_amfi_code(self):
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.cagr.return_value = 0.12
            mock_nav.consistency_score.return_value = 75

            result = mf_analyze(
                amfi_code=TEST_AMFI_CODE,
                scheme_name=TEST_SCHEME_NAME,
                user_id=TEST_USER_ID,
            )

        assert result["ui_data"]["amfi_code"] == TEST_AMFI_CODE
        assert result["ui_data"]["scheme_name"] == TEST_SCHEME_NAME


# ---------------------------------------------------------------------------
# Tests: Authentication enforcement
# ---------------------------------------------------------------------------


class TestMfAnalyzeAuth:
    """Test authentication enforcement."""

    def test_missing_user_id_returns_auth_error(self):
        result = mf_analyze(
            amfi_code=TEST_AMFI_CODE,
            user_id=None,
        )
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_invalid_user_id_returns_auth_error(self):
        result = mf_analyze(
            amfi_code=TEST_AMFI_CODE,
            user_id=0,
        )
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_negative_user_id_returns_auth_error(self):
        result = mf_analyze(
            amfi_code=TEST_AMFI_CODE,
            user_id=-1,
        )
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_unhandled_exception_returns_tool_error(self):
        with patch(
            "finagent.mcp_server.tools.mf_analyze._mf_analyze_impl",
            side_effect=RuntimeError("unexpected crash"),
        ):
            result = mf_analyze(
                amfi_code=TEST_AMFI_CODE,
                user_id=TEST_USER_ID,
            )
        assert result["error"] is True
        assert result["error_type"] == "tool_error"
        assert "Internal error" in result["message"]
        assert "unexpected crash" not in result["message"]


# ---------------------------------------------------------------------------
# Tests: No LLM calls (R16 #3, #5)
# ---------------------------------------------------------------------------


class TestMfAnalyzeNoLLM:
    """Verify the tool does NOT call any LLM."""

    def test_no_llm_import_in_tool(self):
        import finagent.mcp_server.tools.mf_analyze as mod

        source = open(mod.__file__).read()
        assert "from finagent.llm" not in source
        assert "import finagent.llm" not in source
        assert "get_provider" not in source
        assert "LLMProvider" not in source

    def test_no_llm_call_during_execution(self):
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.cagr.return_value = 0.12
            mock_nav.consistency_score.return_value = 75
            mock_nav.volatility.return_value = 0.16
            mock_nav.sharpe_ratio.return_value = 1.1
            mock_nav.max_drawdown.return_value = None
            mock_nav.crash_stress_test.return_value = []
            mock_nav.sip_simulation.return_value = None

            result = mf_analyze(
                amfi_code=TEST_AMFI_CODE,
                scheme_name=TEST_SCHEME_NAME,
                user_id=TEST_USER_ID,
                aspects=["performance", "risk", "stress", "sip_simulation"],
            )

        assert "error" not in result, f"Unexpected error: {result}"


# ---------------------------------------------------------------------------
# Tests: Agent summary builder
# ---------------------------------------------------------------------------


class TestBuildAgentSummary:
    """Tests for the summary text builder."""

    def test_includes_fund_name_and_code(self):
        summary = _build_agent_summary("Test Fund", "123456", {"performance": {"cagr_1y_pct": 10.0}})
        assert "Test Fund" in summary
        assert "123456" in summary

    def test_includes_performance_data(self):
        aspects_data = {
            "performance": {
                "cagr_1y_pct": 8.0,
                "cagr_3y_pct": 12.0,
                "consistency_score_3y_pct": 78,
            }
        }
        summary = _build_agent_summary("Fund X", "111111", aspects_data)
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
        summary = _build_agent_summary("Fund Y", "222222", aspects_data)
        assert "18.0%" in summary
        assert "1.2" in summary
        assert "35.2%" in summary

    def test_includes_stress_data(self):
        aspects_data = {
            "stress": [
                {"label": "COVID 2020", "drawdown_pct": 35.0, "recovery_months": 5},
            ]
        }
        summary = _build_agent_summary("Fund Z", "333333", aspects_data)
        assert "COVID 2020" in summary
        assert "35.0%" in summary
        assert "5mo" in summary

    def test_includes_sip_sim_data(self):
        aspects_data = {
            "sip_simulation": {
                "monthly_amount": 10000,
                "months": 60,
                "total_invested": 600000,
                "final_value": 850000,
                "xirr_pct": 14.2,
            }
        }
        summary = _build_agent_summary("Fund W", "444444", aspects_data)
        assert "600,000" in summary
        assert "850,000" in summary
        assert "14.2%" in summary
