"""Unit tests for the insurance_search MCP tool.

Tests the tool's underlying logic directly (bypassing FastMCP transport)
by calling the implementation function with a valid CallContext.

Validates: Requirement 5.3, 5.4, 16.5
"""

import json
import os
import logging
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

# Set the MCP secret before importing the tool module
os.environ.setdefault("ARTH_MCP_SECRET", "test-secret-minimum-16-bytes!!")

from finagent.mcp_server.context import CallContext
from finagent.mcp_server.tools.insurance_search import (
    _insurance_search_impl,
    _lookup_premium,
    _search_term,
    _DATA,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def ctx():
    """Create a test CallContext."""
    adapter = logging.LoggerAdapter(
        logging.getLogger("test"), extra={"user_id": 1, "conversation_id": 1}
    )
    return CallContext(user_id=1, conversation_id=1, log=adapter)


@pytest.fixture
def plans_data():
    """Load the actual plans data for reference."""
    return json.loads(_DATA.read_text())


# ---------------------------------------------------------------------------
# Tests: _lookup_premium helper
# ---------------------------------------------------------------------------


class TestLookupPremium:
    def test_exact_age_match(self):
        table = {"30_1Cr_M": 10500}
        assert _lookup_premium(table, 30, 10000000) == 10500

    def test_nearby_age_floor(self):
        """Age 32 should try 30 (floor to nearest 5)."""
        table = {"30_1Cr_M": 10500}
        assert _lookup_premium(table, 32, 10000000) == 10500

    def test_nearby_age_ceil(self):
        """Age 33 should try 35 (ceil to nearest 5) if floor not found."""
        table = {"35_1Cr_M": 14200}
        assert _lookup_premium(table, 33, 10000000) == 14200

    def test_cover_50L(self):
        table = {"30_50L_M": 6200}
        assert _lookup_premium(table, 30, 5000000) == 6200

    def test_cover_2Cr(self):
        table = {"30_2Cr_M": 18200}
        assert _lookup_premium(table, 30, 20000000) == 18200

    def test_no_match_returns_none(self):
        table = {"30_1Cr_M": 10500}
        assert _lookup_premium(table, 50, 10000000) is None


# ---------------------------------------------------------------------------
# Tests: _search_term
# ---------------------------------------------------------------------------


class TestSearchTerm:
    def test_returns_results_for_valid_input(self):
        result = _search_term(age=30, cover_amount=10000000, budget_monthly=None)
        assert "agent_summary" in result
        assert "ui_data" in result
        assert result["ui_component"] == "comparison_table"
        assert len(result["ui_data"]["items"]) > 0

    def test_results_sorted_by_premium(self):
        result = _search_term(age=30, cover_amount=10000000, budget_monthly=None)
        items = result["ui_data"]["items"]
        premiums = [i["premium_monthly"] for i in items]
        assert premiums == sorted(premiums)

    def test_budget_filter(self):
        # Get all results first
        all_results = _search_term(age=30, cover_amount=10000000, budget_monthly=None)
        all_items = all_results["ui_data"]["items"]

        # Filter with a tight budget
        cheapest_premium = all_items[0]["premium_monthly"]
        result = _search_term(
            age=30, cover_amount=10000000, budget_monthly=cheapest_premium
        )
        items = result["ui_data"]["items"]
        assert all(i["premium_monthly"] <= cheapest_premium for i in items)

    def test_no_results_returns_error(self):
        # Age 99 should not match any plan
        result = _search_term(age=99, cover_amount=10000000, budget_monthly=None)
        assert result["error"] is True
        assert result["error_type"] == "not_found"

    def test_zero_age_returns_error(self):
        result = _search_term(age=0, cover_amount=10000000, budget_monthly=None)
        assert result["error"] is True
        assert result["error_type"] == "validation_error"

    def test_zero_cover_returns_error(self):
        result = _search_term(age=30, cover_amount=0, budget_monthly=None)
        assert result["error"] is True
        assert result["error_type"] == "validation_error"

    def test_result_item_shape(self):
        result = _search_term(age=30, cover_amount=10000000, budget_monthly=None)
        item = result["ui_data"]["items"][0]
        assert "id" in item
        assert "name" in item
        assert "provider" in item
        assert "type" in item
        assert "premium_monthly" in item
        assert "premium_annual" in item
        assert item["premium_annual"] == item["premium_monthly"] * 12
        assert "cover_amount" in item
        assert item["cover_amount"] == 10000000
        assert "csr" in item
        assert "features" in item
        assert "url" in item

    def test_cover_label_crore(self):
        result = _search_term(age=30, cover_amount=10000000, budget_monthly=None)
        assert "₹1Cr" in result["ui_data"]["title"]

    def test_cover_label_lakh(self):
        result = _search_term(age=30, cover_amount=5000000, budget_monthly=None)
        assert "₹50L" in result["ui_data"]["title"]

    def test_budget_filter_no_results(self):
        """Budget too low should return not_found error."""
        result = _search_term(age=30, cover_amount=10000000, budget_monthly=100)
        assert result["error"] is True
        assert result["error_type"] == "not_found"
        assert "budget" in result["message"]


# ---------------------------------------------------------------------------
# Tests: _insurance_search_impl (full tool logic)
# ---------------------------------------------------------------------------


class TestInsuranceSearchImpl:
    def test_term_search_with_explicit_age(self, ctx):
        result = _insurance_search_impl(
            ctx, type="term", cover_amount=10000000, budget_monthly=None, age=30
        )
        assert "agent_summary" in result
        assert "ui_data" in result
        assert result["ui_component"] == "comparison_table"

    def test_term_search_auto_fills_age_from_profile(self, ctx):
        mock_profile = MagicMock()
        mock_profile.age = 35

        with patch(
            "finagent.mcp_server.tools.insurance_search.load_profile",
            return_value=mock_profile,
        ):
            result = _insurance_search_impl(
                ctx, type="term", cover_amount=10000000, budget_monthly=None, age=None
            )
        assert "agent_summary" in result
        assert "ui_data" in result

    def test_term_search_no_age_no_profile_returns_error(self, ctx):
        with patch(
            "finagent.mcp_server.tools.insurance_search.load_profile",
            return_value=None,
        ):
            result = _insurance_search_impl(
                ctx, type="term", cover_amount=10000000, budget_monthly=None, age=None
            )
        assert result["error"] is True
        assert result["error_type"] == "validation_error"
        assert "age" in result["message"].lower()

    def test_health_type_not_supported(self, ctx):
        result = _insurance_search_impl(
            ctx, type="health", cover_amount=10000000, budget_monthly=None, age=30
        )
        assert result["error"] is True
        assert result["error_type"] == "not_supported"
        assert "health" in result["message"]

    def test_unknown_type_not_supported(self, ctx):
        result = _insurance_search_impl(
            ctx, type="vehicle", cover_amount=10000000, budget_monthly=None, age=30
        )
        assert result["error"] is True
        assert result["error_type"] == "not_supported"

    def test_with_budget_filter(self, ctx):
        result = _insurance_search_impl(
            ctx, type="term", cover_amount=10000000, budget_monthly=12000, age=30
        )
        if "agent_summary" in result:
            items = result["ui_data"]["items"]
            assert all(i["premium_monthly"] <= 12000 for i in items)

    def test_explicit_age_overrides_profile(self, ctx):
        """When age is explicitly provided, profile should not be consulted."""
        with patch(
            "finagent.mcp_server.tools.insurance_search.load_profile"
        ) as mock_load:
            result = _insurance_search_impl(
                ctx, type="term", cover_amount=10000000, budget_monthly=None, age=30
            )
            mock_load.assert_not_called()
        assert "agent_summary" in result


# ---------------------------------------------------------------------------
# Tests: Full tool function (with envelope auth)
# ---------------------------------------------------------------------------


class TestInsuranceSearchToolAuth:
    def test_missing_envelope_returns_auth_error(self):
        from finagent.mcp_server.tools.insurance_search import insurance_search

        result = insurance_search(
            envelope=None,
            user_id=1,
            type="term",
            cover_amount=10000000,
        )
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_invalid_envelope_returns_auth_error(self):
        from finagent.mcp_server.tools.insurance_search import insurance_search

        result = insurance_search(
            envelope={"bad": "data"},
            user_id=1,
            type="term",
            cover_amount=10000000,
        )
        assert result["error"] is True
        assert result["error_type"] == "auth_error"
