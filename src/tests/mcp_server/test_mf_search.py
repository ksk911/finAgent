"""Integration tests for mf_search MCP tool against the live MF data API.

These tests validate that the mf_search tool correctly handles real user
queries by calling the internal MF data API at localhost:7600.

Requires: MF data API running at http://localhost:7600 with seeded data.

Run: .venv/bin/pytest tests/mcp_server/test_mf_search.py -v
"""

import pytest

from finagent.mcp_server.tools.mf_search import mf_search


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _ok(result: dict) -> bool:
    """Return True if the result is a successful (non-error) response."""
    return not result.get("error", False)


def _has_results(result: dict, min_count: int = 1) -> bool:
    return _ok(result) and result.get("count", 0) >= min_count


# ---------------------------------------------------------------------------
# Category searches
# ---------------------------------------------------------------------------


class TestCategorySearches:
    """User asks for best/top funds in a category."""

    def test_best_liquid_funds(self):
        """'Best liquid funds' → category filter, sort by expense_ratio."""
        r = mf_search(
            query="liquid",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
            sort_by="expense_ratio",
        )
        assert _has_results(r, 3), f"Expected liquid funds, got: {r}"
        # All should be direct plans
        for fund in r["results"]:
            assert fund["plan"] == "direct"

    def test_top_performing_small_cap_5y(self):
        """'Top performing small cap in last 5 years' → sort by return_5y."""
        r = mf_search(
            query="small cap",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
            sort_by="return_5y",
        )
        assert _has_results(r, 3), f"Expected small cap funds, got: {r}"
        # Results should be sorted by 5Y return descending
        returns = [f.get("return_5y") for f in r["results"] if f.get("return_5y") is not None]
        assert returns == sorted(returns, reverse=True), "Not sorted by 5Y return desc"

    def test_cheapest_index_fund_nifty_50(self):
        """'Cheapest index fund tracking Nifty 50' → sort by expense_ratio."""
        r = mf_search(
            query="nifty 50 index",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
            sort_by="expense_ratio",
        )
        assert _has_results(r, 1), f"Expected nifty 50 index funds, got: {r}"

    def test_lowest_risk_flexi_cap(self):
        """'Which flexi cap has lowest risk?' → sort by volatility."""
        r = mf_search(
            query="flexi cap",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
            sort_by="volatility",
        )
        assert _has_results(r, 3), f"Expected flexi cap funds, got: {r}"
        # Results should be sorted by volatility ascending
        vols = [f.get("volatility") for f in r["results"] if f.get("volatility") is not None]
        assert vols == sorted(vols), "Not sorted by volatility asc"

    def test_large_cap_min_aum(self):
        """'Large cap funds with AUM over 10,000 crores' → AUM filter."""
        r = mf_search(
            query="large cap",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
            min_aum=10000,
        )
        # May return empty if AUM data not populated — that's acceptable
        if _has_results(r):
            for fund in r["results"]:
                if fund.get("aum_cr") is not None:
                    assert fund["aum_cr"] >= 10000

    def test_tax_saving_elss(self):
        """'Tax saving funds' → category = ELSS."""
        r = mf_search(
            query="ELSS",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
            sort_by="return_3y",
        )
        assert _has_results(r, 3), f"Expected ELSS funds, got: {r}"

    def test_international_global_funds(self):
        """'International/global funds' → category filter."""
        r = mf_search(
            query="international",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
        )
        assert _has_results(r, 1), f"Expected international funds, got: {r}"

    def test_debt_funds_low_duration(self):
        """'Debt funds with low duration' → sub-category filter."""
        r = mf_search(
            query="low duration",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
            asset_class="debt",
        )
        assert _has_results(r, 1), f"Expected low duration debt funds, got: {r}"

    def test_gilt_funds(self):
        """'Gilt funds' → category search."""
        r = mf_search(
            query="gilt",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
        )
        assert _has_results(r, 2), f"Expected gilt funds, got: {r}"

    def test_money_market_funds(self):
        """'Money market funds' → category search."""
        r = mf_search(
            query="money market",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
        )
        assert _has_results(r, 2), f"Expected money market funds, got: {r}"

    def test_hybrid_funds(self):
        """'Hybrid funds' → asset_class filter."""
        r = mf_search(
            query="hybrid",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
            asset_class="hybrid",
        )
        assert _has_results(r, 2), f"Expected hybrid funds, got: {r}"

    def test_sector_pharma_funds(self):
        """'Sector funds in pharma' → theme/sector filter."""
        r = mf_search(
            query="pharma",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
        )
        assert _has_results(r, 1), f"Expected pharma sector funds, got: {r}"

    def test_mid_cap_funds(self):
        """'Mid cap funds' → category search."""
        r = mf_search(
            query="mid cap",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
        )
        assert _has_results(r, 3), f"Expected mid cap funds, got: {r}"


# ---------------------------------------------------------------------------
# Specific fund lookups
# ---------------------------------------------------------------------------


class TestFundLookups:
    """User asks about a specific fund by name."""

    def test_parag_parikh_flexi_cap(self):
        """'Tell me about Parag Parikh Flexi Cap' → name lookup."""
        r = mf_search(
            query="parag parikh flexi cap",
            user_id=1,
            limit=5,
        )
        assert _has_results(r, 1), f"Expected PPFAS fund, got: {r}"
        names = [f["scheme_name"].lower() for f in r["results"]]
        assert any("parag parikh" in n for n in names)

    def test_hdfc_funds_by_house(self):
        """'HDFC funds' → fund_house filter."""
        r = mf_search(
            query="HDFC",
            user_id=1,
            limit=5,
            fund_house="HDFC",
        )
        assert _has_results(r, 1), f"Expected HDFC funds, got: {r}"

    def test_fund_manager_lookup(self):
        """'Rajeev Thakkar manages which fund?' → fund_manager search."""
        r = mf_search(
            query="Rajeev Thakkar",
            user_id=1,
            limit=5,
        )
        # fund_manager field is not yet populated in the API data.
        # Once populated, this should find Parag Parikh funds.
        if _has_results(r):
            names = [f["scheme_name"].lower() for f in r["results"]]
            assert any("parag parikh" in n for n in names)
        else:
            # Acceptable until fund_manager data is seeded
            assert r["error_type"] == "not_found"

    def test_sbi_elss(self):
        """'SBI ELSS fund' → fund_house + category."""
        r = mf_search(
            query="SBI ELSS",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
        )
        # SBI may call it "tax saver" or "ELSS"
        assert _ok(r) or r.get("error_type") == "not_found"

    def test_axis_liquid_fund(self):
        """'How much does Axis Liquid Fund manage?' → specific lookup."""
        r = mf_search(
            query="axis liquid",
            user_id=1,
            limit=3,
            direct_only=True,
            include_dividend_plans=False,
        )
        assert _has_results(r, 1), f"Expected Axis Liquid fund, got: {r}"

    def test_compare_two_funds(self):
        """'Compare HDFC Flexi Cap vs Parag Parikh' → two separate lookups."""
        r1 = mf_search(query="HDFC flexi cap", user_id=1, limit=2, direct_only=True, include_dividend_plans=False)
        r2 = mf_search(query="parag parikh flexi cap", user_id=1, limit=2, direct_only=True, include_dividend_plans=False)
        assert _has_results(r1, 1), f"Expected HDFC flexi cap, got: {r1}"
        assert _has_results(r2, 1), f"Expected PPFAS flexi cap, got: {r2}"


# ---------------------------------------------------------------------------
# Sort by risk/quality metrics
# ---------------------------------------------------------------------------


class TestRiskMetricSorts:
    """User asks for funds ranked by risk or quality metrics."""

    def test_best_sharpe_ratio(self):
        """'Which fund has the best Sharpe ratio?' → sort by sharpe."""
        r = mf_search(
            query="large cap",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
            sort_by="sharpe",
        )
        assert _has_results(r, 3), f"Expected large cap funds sorted by sharpe, got: {r}"
        sharpes = [f.get("sharpe_ratio") for f in r["results"] if f.get("sharpe_ratio") is not None]
        if len(sharpes) >= 2:
            assert sharpes == sorted(sharpes, reverse=True), "Not sorted by sharpe desc"

    def test_lowest_drawdown_mid_cap(self):
        """'Lowest drawdown mid cap fund' → sort by max_drawdown."""
        r = mf_search(
            query="mid cap",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
            sort_by="max_drawdown",
        )
        assert _has_results(r, 3), f"Expected mid cap funds sorted by drawdown, got: {r}"
        # max_drawdown sorted ascending (lowest/least negative first)
        dds = [f.get("max_drawdown") for f in r["results"] if f.get("max_drawdown") is not None]
        if len(dds) >= 2:
            # Lower absolute drawdown is better — API sorts ascending
            assert dds == sorted(dds), "Not sorted by max_drawdown asc"

    def test_consistent_large_cap(self):
        """'Consistent performers in large cap' → sort by consistency."""
        r = mf_search(
            query="large cap",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
            sort_by="consistency",
        )
        assert _has_results(r, 3), f"Expected large cap funds sorted by consistency, got: {r}"
        scores = [f.get("consistency_score") for f in r["results"] if f.get("consistency_score") is not None]
        if len(scores) >= 2:
            assert scores == sorted(scores, reverse=True), "Not sorted by consistency desc"


# ---------------------------------------------------------------------------
# Filter-based queries
# ---------------------------------------------------------------------------


class TestFilters:
    """User applies specific filters."""

    def test_expense_ratio_filter(self):
        """'Funds with expense ratio below 0.5%' → max_expense_ratio filter."""
        r = mf_search(
            query="fund",
            user_id=1,
            limit=5,
            direct_only=True,
            include_dividend_plans=False,
            max_expense_ratio=0.005,
        )
        # May return empty if ER data not populated
        if _has_results(r):
            for fund in r["results"]:
                if fund.get("expense_ratio") is not None:
                    assert fund["expense_ratio"] <= 0.005

    def test_fund_house_filter(self):
        """Filter by fund house name."""
        r = mf_search(
            query="growth",
            user_id=1,
            limit=5,
            fund_house="Axis",
            direct_only=True,
            include_dividend_plans=False,
        )
        if _has_results(r):
            for fund in r["results"]:
                assert "axis" in fund.get("fund_house", "").lower()

    def test_asset_class_equity(self):
        """Filter by equity asset class."""
        r = mf_search(
            query="cap",
            user_id=1,
            limit=5,
            asset_class="equity",
            direct_only=True,
            include_dividend_plans=False,
        )
        assert _has_results(r, 3), f"Expected equity funds, got: {r}"
        for fund in r["results"]:
            assert fund.get("asset_class") == "equity"


# ---------------------------------------------------------------------------
# Validation and edge cases
# ---------------------------------------------------------------------------


class TestValidation:
    """Input validation and error handling."""

    def test_empty_query(self):
        r = mf_search(query="", user_id=1)
        assert r["error"] is True
        assert r["error_type"] == "validation_error"

    def test_missing_user_id(self):
        r = mf_search(query="liquid", user_id=None)
        assert r["error"] is True
        assert r["error_type"] == "auth_error"

    def test_invalid_sort_by(self):
        r = mf_search(query="liquid", user_id=1, sort_by="invalid")
        assert r["error"] is True
        assert r["error_type"] == "validation_error"

    def test_invalid_asset_class(self):
        r = mf_search(query="liquid", user_id=1, asset_class="crypto")
        assert r["error"] is True
        assert r["error_type"] == "validation_error"

    def test_limit_clamped_to_max(self):
        """Limit above 100 should be clamped."""
        r = mf_search(query="flexi cap", user_id=1, limit=150, direct_only=True, include_dividend_plans=False)
        if _has_results(r):
            assert r["count"] <= 100

    def test_nonexistent_fund(self):
        """Searching for a fund that doesn't exist."""
        r = mf_search(query="xyznonexistentfund12345", user_id=1)
        assert r.get("error") is True
        assert r["error_type"] == "not_found"


# ---------------------------------------------------------------------------
# Response shape
# ---------------------------------------------------------------------------


class TestResponseShape:
    """Validate the response structure."""

    def test_success_response_keys(self):
        r = mf_search(query="flexi cap", user_id=1, limit=3, direct_only=True, include_dividend_plans=False)
        assert "agent_summary" in r
        assert "results" in r
        assert "count" in r
        assert isinstance(r["agent_summary"], str)
        assert isinstance(r["results"], list)
        assert isinstance(r["count"], int)

    def test_result_item_has_core_fields(self):
        r = mf_search(query="flexi cap", user_id=1, limit=1, direct_only=True, include_dividend_plans=False)
        assert _has_results(r)
        fund = r["results"][0]
        # Core identity fields
        assert "amfi_code" in fund
        assert "scheme_name" in fund
        assert "fund_house" in fund
        assert "plan" in fund
        # Return fields
        assert "return_1y" in fund
        assert "return_3y" in fund
        assert "return_5y" in fund
        # Risk fields
        assert "volatility" in fund
        assert "sharpe_ratio" in fund
        assert "max_drawdown" in fund

    def test_error_response_keys(self):
        r = mf_search(query="", user_id=1)
        assert r["error"] is True
        assert "error_type" in r
        assert "message" in r
