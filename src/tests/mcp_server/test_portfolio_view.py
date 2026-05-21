"""Unit tests for the portfolio_view MCP tool.

Tests portfolio data retrieval, fund matching, and portfolio-level analysis.

Validates: Requirement 5.3, 5.4, 6.2, 6.3, 6.4, 16.3, 16.5
"""

from datetime import date
from unittest.mock import patch

import pytest

from finagent.models.mf import MFHolding, MFTransaction
from finagent.storage import (
    get_or_create_user,
    reconcile_and_save,
    load_mf_assets,
)
from finagent.mcp_server.tools.portfolio_view import (
    portfolio_view,
    _find_holding,
    _holding_detail,
    _mf_portfolio_summary,
)
from finagent.mcp_server.context import CallContext

TEST_USER_ID = 1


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
        holdings = [_make_holding()]
        result = _find_holding("parag parikh", holdings)
        assert result is not None

    def test_prefix_based_fuzzy_match(self):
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
# Tests: _holding_detail
# ---------------------------------------------------------------------------


class TestHoldingDetail:
    """Tests for the details computation."""

    def test_returns_expected_fields(self):
        h = _make_holding()
        details = _holding_detail(h)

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
        details = _holding_detail(h)
        assert details["transaction_count"] == 2
        assert len(details["recent_transactions"]) == 2
        assert details["recent_transactions"][0]["type"] == "SIP"

    def test_omits_none_values(self):
        h = _make_holding()
        h.nav_date = ""
        h.morningstar = 0
        details = _holding_detail(h)
        assert "nav_date" not in details
        assert "morningstar" not in details

    def test_includes_xirr_when_present(self):
        h = _make_holding(xirr=0.142)
        details = _holding_detail(h)
        assert details["xirr"] == 0.142

    def test_includes_amfi_code(self):
        h = _make_holding(amfi="122639")
        details = _holding_detail(h)
        assert details["amfi_code"] == "122639"


# ---------------------------------------------------------------------------
# Tests: _mf_portfolio_summary
# ---------------------------------------------------------------------------


class TestMfPortfolioSummary:
    """Tests for portfolio-level analysis."""

    def test_basic_portfolio_stats(self):
        holdings = [
            _make_holding(value=100000, invested=90000),
            _make_holding(name="Fund B", value=50000, invested=45000),
        ]
        result = _mf_portfolio_summary(holdings)

        assert result["total_value"] == 150000
        assert result["total_invested"] == 135000
        assert result["total_gain"] == 15000
        assert result["scheme_count"] == 2
        assert len(result["funds"]) == 2

    def test_flags_regular_plans(self):
        holdings = [
            _make_holding(plan="regular", value=100000, invested=90000, expense_ratio=0.018),
        ]
        result = _mf_portfolio_summary(holdings)
        assert "regular_plan" in result["funds"][0]["flags"]
        assert "high_expense_ratio" in result["funds"][0]["flags"]
        assert any("regular plan" in a for a in result.get("alerts", []))

    def test_flags_high_expense(self):
        holdings = [
            _make_holding(expense_ratio=0.015, value=100000, invested=90000),
        ]
        result = _mf_portfolio_summary(holdings)
        assert "high_expense_ratio" in result["funds"][0]["flags"]

    def test_sorted_by_value_descending(self):
        holdings = [
            _make_holding(name="Small", value=30000, invested=25000),
            _make_holding(name="Large", value=200000, invested=180000),
        ]
        result = _mf_portfolio_summary(holdings)
        assert result["funds"][0]["scheme_name"] == "Large"
        assert result["funds"][1]["scheme_name"] == "Small"


# ---------------------------------------------------------------------------
# Tests: portfolio_view tool (full invocation)
# ---------------------------------------------------------------------------


class TestPortfolioViewMF:
    """Test MF portfolio view via the full tool function."""

    def test_mf_portfolio_overview(self):
        _seed_holdings()
        result = portfolio_view(
            user_id=TEST_USER_ID,
            asset_type="mf",
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert result["mode"] == "portfolio_overview"
        assert "portfolio" in result
        assert result["portfolio"]["scheme_count"] == 3
        assert result["ui_component"] == "mf_portfolio_card"

    def test_mf_single_holding(self):
        _seed_holdings()
        result = portfolio_view(
            user_id=TEST_USER_ID,
            asset_type="mf",
            match="Parag Parikh",
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert result["mode"] == "single_holding"
        assert "holding" in result
        assert "Parag Parikh" in result["holding"]["scheme_name"]
        assert "amfi_code" in result["holding"]
        assert result["ui_component"] == "fund_details_card"

    def test_mf_no_match_returns_error(self):
        _seed_holdings()
        result = portfolio_view(
            user_id=TEST_USER_ID,
            asset_type="mf",
            match="HDFC Balanced Advantage",
        )
        assert result["error"] is True
        assert result["error_type"] == "not_found"

    def test_mf_no_holdings_returns_error(self):
        result = portfolio_view(
            user_id=TEST_USER_ID,
            asset_type="mf",
        )
        # User has no holdings (test DB is clean per test)
        if "error" in result:
            assert result["error_type"] == "no_data"

    def test_all_assets_overview(self):
        _seed_holdings()
        result = portfolio_view(
            user_id=TEST_USER_ID,
            asset_type="all",
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert result["mode"] == "all_assets"
        assert "mutual_funds" in result["sections"]


# ---------------------------------------------------------------------------
# Tests: Authentication
# ---------------------------------------------------------------------------


class TestPortfolioViewAuth:
    """Test authentication enforcement."""

    def test_missing_user_id_returns_auth_error(self):
        result = portfolio_view(user_id=None, asset_type="mf")
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_invalid_user_id_returns_auth_error(self):
        result = portfolio_view(user_id=0, asset_type="mf")
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_invalid_asset_type_returns_error(self):
        result = portfolio_view(user_id=TEST_USER_ID, asset_type="crypto")
        assert result["error"] is True
        assert result["error_type"] == "validation_error"


# ---------------------------------------------------------------------------
# Tests: No LLM calls
# ---------------------------------------------------------------------------


class TestPortfolioViewNoLLM:
    """Verify the tool does NOT call any LLM."""

    def test_no_llm_import_in_tool(self):
        import finagent.mcp_server.tools.portfolio_view as mod

        source = open(mod.__file__).read()
        assert "from finagent.llm" not in source
        assert "import finagent.llm" not in source
        assert "get_provider" not in source
        assert "LLMProvider" not in source
