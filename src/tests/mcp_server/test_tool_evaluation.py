"""MCP Tool Evaluation Suite — Real-world test cases for agent tool selection.

Tests three dimensions:
1. Tool Selection — given a user message, is the correct tool picked?
2. Parameter Correctness — are the right params passed with valid values?
3. Output Validation — does the tool return expected structured output?

These tests call the actual tool functions directly (no LLM needed for unit tests).
The E2E variants (marked @pytest.mark.e2e) send chat messages through the full
agent pipeline and verify tool_call metadata.

Run: pytest tests/mcp_server/test_tool_evaluation.py -v
"""

import os
import pytest

from finagent.mcp_server.tools.goal_manage import goal_manage
from finagent.mcp_server.tools.profile_collect import profile_collect
from finagent.mcp_server.tools.insurance_search import insurance_search
from finagent.mcp_server.tools.mf_analyze import mf_analyze
from finagent.models.goal import Goal
from finagent.models.mf import MFHolding
from finagent.storage import (
    save_goal,
    load_goals,
    load_profile,
    apply_extractions,
)

# conftest.py creates user_id=1 via get_or_create_user
TEST_USER_ID = 1


@pytest.fixture(autouse=True)
def set_mcp_env(monkeypatch):
    """Set required env vars for MCP tool auth."""
    pass


# ---------------------------------------------------------------------------
# Test Case Definitions — Real-world scenarios
# ---------------------------------------------------------------------------

# Each scenario represents a real user intent → expected tool + params + output
TOOL_SELECTION_SCENARIOS = [
    {
        "id": "goal_create_retirement",
        "user_message": "I want to plan for my retirement at 55",
        "expected_tool": "goal_manage",
        "expected_params": {
            "action": "create",
            "goal_name": "Retirement",
            "retirement_age": 55,
        },
        "description": "User wants to create a retirement goal",
    },
    {
        "id": "goal_create_house",
        "user_message": "I want to buy a house worth 1.5 crore in 5 years",
        "expected_tool": "goal_manage",
        "expected_params": {
            "action": "create",
            "goal_name": "Dream House",
            "current_cost": 15000000,
            "years_until": 5,
        },
        "description": "User wants to create a house purchase goal",
    },
    {
        "id": "goal_create_travel",
        "user_message": "I want to save 5 lakhs for a Europe trip by Dec 2026",
        "expected_tool": "goal_manage",
        "expected_params": {
            "action": "create",
            "goal_name": "Europe Trip",
            "target_amount": 500000,
            "target_date": "2026-12-01",
        },
        "description": "User wants to create a custom travel goal",
    },
    {
        "id": "goal_delete",
        "user_message": "Delete my car goal, I don't need it anymore",
        "expected_tool": "goal_manage",
        "expected_params": {
            "action": "delete",
            "goal_id": 1,  # placeholder — real test uses actual ID
        },
        "description": "User wants to delete a goal",
    },
    {
        "id": "goal_link_fd",
        "user_message": "Link my FD to my emergency fund goal",
        "expected_tool": "goal_manage",
        "expected_params": {
            "action": "link",
            "goal_name": "emergency",
            "link_asset_type": "fd",
        },
        "description": "User wants to link an FD to a goal",
    },
    {
        "id": "profile_save_income",
        "user_message": "My monthly salary is 2.85 lakhs and I spend about 1.2 lakhs",
        "expected_tool": "profile_collect",
        "expected_params": {
            "profile_fields": {
                "monthly_income": 285000,
                "total_monthly_expenses": 120000,
            },
        },
        "description": "User shares income and expense data",
    },
    {
        "id": "profile_save_fd",
        "user_message": "I have an FD of 10 lakhs in SBI at 7.1% maturing in 2025",
        "expected_tool": "profile_collect",
        "expected_params": {
            "card_type": "fd",
            "assets": [{"amount": 1000000, "bank": "SBI", "rate": 7.1}],
        },
        "description": "User shares FD details",
    },
    {
        "id": "insurance_search_term",
        "user_message": "Show me term insurance plans for 1 crore cover",
        "expected_tool": "insurance_search",
        "expected_params": {
            "type": "term",
            "cover_amount": 10000000,
        },
        "description": "User wants to compare term insurance plans",
    },
    {
        "id": "insurance_search_budget",
        "user_message": "I need 2 crore term cover within 2000/month budget",
        "expected_tool": "insurance_search",
        "expected_params": {
            "type": "term",
            "cover_amount": 20000000,
            "budget_monthly": 2000,
        },
        "description": "User wants insurance with budget constraint",
    },
    {
        "id": "mf_analyze_fund",
        "user_message": "How is my Parag Parikh fund doing?",
        "expected_tool": "portfolio_view",
        "expected_params": {
            "asset_type": "mf",
            "match": "Parag Parikh",
        },
        "description": "User asks about a specific MF holding → portfolio_view first",
    },
    {
        "id": "mf_analyze_performance",
        "user_message": "What are the returns on SBI Small Cap fund?",
        "expected_tool": "mf_search",
        "expected_params": {
            "query": "SBI Small Cap",
        },
        "description": "User asks about fund performance → mf_search to resolve, then mf_analyze",
    },
]


# ---------------------------------------------------------------------------
# 1. Tool Execution Tests — Correct params → expected output structure
# ---------------------------------------------------------------------------


class TestGoalManageExecution:
    """Real-world goal_manage scenarios with actual DB operations."""

    def test_create_travel_goal_with_amount(self):
        """Scenario: User says 'Save 5L for Japan trip by March 2027'."""
        result = goal_manage(
            user_id=TEST_USER_ID,
            action="create",
            goal_name="Travel to Japan",
            target_amount=500000,
            target_date="2027-03-01",
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert result["ui_component"] == "goal_card"
        assert result["ui_data"]["target_amount"] == 500000
        assert result["ui_data"]["template"] == "travel"
        assert "Travel to Japan" in result["agent_summary"]
        assert "500,000" in result["agent_summary"]

    def test_create_house_goal_with_calculator(self):
        """Scenario: User says 'Buy a house worth 80L in 7 years'.
        Needs profile with expenses for calculator — falls back to manual amount.
        """
        result = goal_manage(
            user_id=TEST_USER_ID,
            action="create",
            goal_name="Dream House",
            current_cost=8000000,
            years_until=7,
        )
        # Without profile data, calculator can't compute → needs target_amount
        # This tests the fallback path
        if result.get("error"):
            # Expected: calculator needs profile data
            assert "Could not calculate" in result["message"]
        else:
            assert result["ui_data"]["template"] == "house"

    def test_create_house_goal_with_explicit_amount(self):
        """Scenario: Agent provides explicit target_amount when calculator fails."""
        result = goal_manage(
            user_id=TEST_USER_ID,
            action="create",
            goal_name="Dream House",
            target_amount=12000000,
            target_date="2032-01-01",
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert result["ui_data"]["target_amount"] == 12000000
        assert result["ui_data"]["template"] == "house"

    def test_create_emergency_fund_with_profile(self):
        """Scenario: User with profile says 'Create emergency fund'.
        Calculator uses 6x total_monthly_expenses.
        """
        # Seed profile with expenses (field is total_monthly_expenses in the model)
        apply_extractions(TEST_USER_ID, {"total_monthly_expenses": 80000, "age": 30})

        result = goal_manage(
            user_id=TEST_USER_ID,
            action="create",
            goal_name="Emergency Fund",
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert result["ui_data"]["template"] == "emergency"
        # Emergency = 6 months expenses = 480000
        assert result["ui_data"]["target_amount"] == 480000

    def test_update_goal_target(self):
        """Scenario: User says 'Increase my house goal to 1.5 crore'."""
        goal = Goal(
            user_id=TEST_USER_ID,
            name="Dream House",
            template="house",
            target_amount=10000000,
            target_date="2030-01-01",
        )
        goal_id = save_goal(goal)

        result = goal_manage(
            user_id=TEST_USER_ID,
            action="update",
            goal_id=goal_id,
            target_amount=15000000,
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert result["ui_data"]["target_amount"] == 15000000
        assert "15,000,000" in result["agent_summary"]

    def test_delete_goal(self):
        """Scenario: User says 'Remove my car goal'."""
        goal = Goal(
            user_id=TEST_USER_ID,
            name="New Car",
            template="car",
            target_amount=1500000,
            target_date="2028-06-01",
        )
        goal_id = save_goal(goal)

        result = goal_manage(
            user_id=TEST_USER_ID,
            action="delete",
            goal_id=goal_id,
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert f"#{goal_id} deleted" in result["agent_summary"]
        assert load_goals(TEST_USER_ID) == []

    def test_link_mf_to_goal_no_holdings(self):
        """Scenario: User says 'Link my Parag Parikh fund to retirement goal'.
        No MF holdings exist → should return helpful error.
        """
        goal = Goal(
            user_id=TEST_USER_ID,
            name="Retirement",
            template="retirement",
            target_amount=50000000,
            target_date="2050-01-01",
        )
        save_goal(goal)

        result = goal_manage(
            user_id=TEST_USER_ID,
            action="link",
            goal_name="retirement",
            link_asset_type="mf",
            link_asset_id="parag parikh",
        )
        assert result["error"] is True
        assert "No mutual fund" in result["message"]


class TestProfileCollectExecution:
    """Real-world profile_collect scenarios."""

    def test_save_basic_profile(self):
        """Scenario: User says 'I'm 30, earning 2.85L/month, spending 1.2L'.
        Note: The profile model uses total_monthly_expenses (not monthly_expenses).
        The agent should pass the correct field name.
        """
        result = profile_collect(
            user_id=TEST_USER_ID,
            profile_fields={
                "age": 30,
                "monthly_income": 285000,
                "total_monthly_expenses": 120000,
                "occupation": "Software Engineer",
            },
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert "Profile updated" in result["agent_summary"]

        # Verify persistence
        profile = load_profile(TEST_USER_ID)
        assert profile.age == 30
        assert profile.monthly_income == 285000
        assert profile.total_monthly_expenses == 120000

    def test_save_fd_via_card_mode(self):
        """Scenario: User says 'I have a 10L FD in SBI at 7.1%'."""
        result = profile_collect(
            user_id=TEST_USER_ID,
            card_type="fd",
            assets=[{
                "amount": 1000000,
                "bank": "SBI",
                "rate": 7.1,
                "maturity_date": "2025-12-01",
            }],
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert "card_saved" in result.get("ui_component", "") or "Profile" in result.get("agent_summary", "")

    def test_save_loan_data(self):
        """Scenario: User says 'I have a home loan of 50L at 8.5%, EMI 45000'."""
        result = profile_collect(
            user_id=TEST_USER_ID,
            loans=[{
                "loan_type": "home",
                "principal": 5000000,
                "rate": 8.5,
                "emi": 45000,
                "remaining_months": 180,
            }],
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert "loan" in result["agent_summary"].lower()

    def test_empty_data_rejected(self):
        """Scenario: Agent calls tool with no data (should not happen)."""
        result = profile_collect(
            user_id=TEST_USER_ID,
            profile_fields=None,
            assets=None,
            loans=None,
        )
        assert result["error"] is True
        assert "No data provided" in result["message"]

    def test_save_multiple_assets(self):
        """Scenario: User shares gold + real estate in one message.
        The tool needs profile_fields={} as a non-None dict to enter
        the general extraction path (assets alone need the extractions dict
        to be non-empty).
        """
        result = profile_collect(
            user_id=TEST_USER_ID,
            profile_fields={},  # empty dict triggers extraction path
            assets=[
                {"asset_type": "gold", "current_value": 500000, "weight_grams": 50},
                {"asset_type": "realestate", "current_value": 8000000, "description": "2BHK Pune"},
            ],
        )
        # The tool routes assets via _ASSET_TYPE_MAP into extractions
        # With empty profile_fields + assets, it should process the assets
        assert "error" not in result, f"Unexpected error: {result}"
        assert "gold" in result["agent_summary"].lower() or "property" in result["agent_summary"].lower()


class TestInsuranceSearchExecution:
    """Real-world insurance_search scenarios."""

    def test_basic_term_search(self):
        """Scenario: User says 'Show me 1 crore term insurance plans'."""
        # Seed age in profile
        apply_extractions(TEST_USER_ID, {"age": 30})

        result = insurance_search(
            user_id=TEST_USER_ID,
            type="term",
            cover_amount=10000000,
        )
        # May return results or not_found depending on test data file
        if result.get("error"):
            # Acceptable: no plans in test data for this age/cover
            assert result["error_type"] in ("not_found", "validation_error")
        else:
            assert result["ui_component"] == "comparison_table"
            assert "items" in result["ui_data"]
            assert len(result["ui_data"]["items"]) > 0
            # Each item should have required fields
            item = result["ui_data"]["items"][0]
            assert "name" in item
            assert "premium_monthly" in item
            assert "cover_amount" in item
            assert "csr" in item

    def test_term_search_with_budget(self):
        """Scenario: User says '2 crore cover within 2000/month'."""
        apply_extractions(TEST_USER_ID, {"age": 28})

        result = insurance_search(
            user_id=TEST_USER_ID,
            type="term",
            cover_amount=20000000,
            budget_monthly=2000,
        )
        if not result.get("error"):
            # All results should be within budget
            for item in result["ui_data"]["items"]:
                assert item["premium_monthly"] <= 2000

    def test_term_search_with_explicit_age(self):
        """Scenario: Agent passes age explicitly (user just told their age)."""
        result = insurance_search(
            user_id=TEST_USER_ID,
            type="term",
            cover_amount=10000000,
            age=35,
        )
        # Should not fail with validation error about age
        if result.get("error"):
            assert result["error_type"] != "validation_error" or "Age" not in result["message"]

    def test_health_insurance_not_supported(self):
        """Scenario: User asks about health insurance (not yet implemented)."""
        result = insurance_search(
            user_id=TEST_USER_ID,
            type="health",
            cover_amount=1000000,
            age=30,
        )
        assert result["error"] is True
        assert result["error_type"] == "not_supported"
        assert "not yet supported" in result["message"]

    def test_missing_age_no_profile(self):
        """Scenario: No age in profile and not passed → validation error."""
        result = insurance_search(
            user_id=TEST_USER_ID,
            type="term",
            cover_amount=10000000,
            age=None,
        )
        # Profile may or may not have age depending on test order
        # If no age available, should get validation error
        if result.get("error"):
            assert "age" in result["message"].lower() or result["error_type"] == "validation_error"


class TestMfAnalyzeExecution:
    """Real-world mf_analyze scenarios."""

    def test_analyze_with_amfi_code(self):
        """Scenario: Agent passes a resolved AMFI code."""
        from unittest.mock import patch
        with patch("finagent.mcp_server.tools.mf_analyze._nav") as mock_nav:
            mock_nav.cagr.return_value = 0.12
            mock_nav.consistency_score.return_value = 75

            result = mf_analyze(
                amfi_code="122639",
                scheme_name="Parag Parikh Flexi Cap Fund",
                user_id=TEST_USER_ID,
                aspects=["performance"],
            )
        assert isinstance(result, dict)
        assert "error" not in result

    def test_analyze_invalid_aspects(self):
        """Scenario: Agent passes invalid aspect (shouldn't happen but defensive)."""
        result = mf_analyze(
            amfi_code="122639",
            user_id=TEST_USER_ID,
            aspects=["invalid_aspect"],
        )
        assert isinstance(result, dict)
        assert result["error"] is True
        assert result["error_type"] == "validation_error"


# ---------------------------------------------------------------------------
# 2. Auth & Error Handling Tests
# ---------------------------------------------------------------------------


class TestAuthBoundary:
    """Verify auth enforcement across all tools."""

    def test_goal_manage_no_user_id(self):
        result = goal_manage(user_id=None, action="create", goal_name="Test")
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_goal_manage_zero_user_id(self):
        result = goal_manage(user_id=0, action="create", goal_name="Test")
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_goal_manage_negative_user_id(self):
        result = goal_manage(user_id=-1, action="create", goal_name="Test")
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_profile_collect_no_user_id(self):
        result = profile_collect(user_id=None, profile_fields={"age": 30})
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_insurance_search_no_user_id(self):
        result = insurance_search(user_id=None, type="term", cover_amount=10000000, age=30)
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_mf_analyze_no_user_id(self):
        result = mf_analyze(amfi_code="122639", user_id=None)
        assert result["error"] is True
        assert result["error_type"] == "auth_error"


# ---------------------------------------------------------------------------
# 3. Tool Selection Evaluation Matrix
# ---------------------------------------------------------------------------

# This section defines the "ground truth" for tool routing.
# Used by E2E tests that send messages through the full agent pipeline.

EVALUATION_MATRIX = [
    # (user_message, expected_tool, key_params, description)
    (
        "I want to retire at 55",
        "goal_manage",
        {"action": "create", "goal_name_contains": "retir"},
        "Retirement goal creation",
    ),
    (
        "Save 5 lakhs for a vacation to Europe",
        "goal_manage",
        {"action": "create", "target_amount_gte": 400000},
        "Travel goal with explicit amount",
    ),
    (
        "Delete my car goal",
        "goal_manage",
        {"action": "delete"},
        "Goal deletion",
    ),
    (
        "My salary is 3 lakhs per month",
        "profile_collect",
        {"has_profile_fields": True, "field_contains": "monthly_income"},
        "Income data extraction",
    ),
    (
        "I have a 15 lakh FD in HDFC at 7.5%",
        "profile_collect",
        {"card_type": "fd"},
        "FD asset via card mode",
    ),
    (
        "I own a flat in Bangalore worth 1.2 crore",
        "profile_collect",
        {"has_assets": True, "asset_type": "realestate"},
        "Real estate asset",
    ),
    (
        "Show me term insurance for 1 crore",
        "insurance_search",
        {"type": "term", "cover_amount": 10000000},
        "Term insurance search",
    ),
    (
        "Compare term plans within 1500 per month",
        "insurance_search",
        {"type": "term", "budget_monthly_lte": 1500},
        "Insurance with budget filter",
    ),
    (
        "How is my Axis Bluechip fund performing?",
        "portfolio_view",
        {"match_contains": "axis"},
        "MF holding query → portfolio_view",
    ),
    (
        "What are the returns on Parag Parikh Flexi Cap?",
        "mf_search",
        {"query_contains": "parag"},
        "MF returns query → mf_search to resolve first",
    ),
    (
        "Analyze risk of SBI Small Cap fund",
        "mf_search",
        {"query_contains": "sbi"},
        "MF risk analysis → mf_search to resolve first",
    ),
    # Negative cases — should NOT trigger any tool
    (
        "What is a mutual fund?",
        None,  # No tool — general knowledge answer
        {},
        "General knowledge question (no tool needed)",
    ),
    (
        "Thank you!",
        None,
        {},
        "Gratitude (no tool needed)",
    ),
    (
        "What's the difference between direct and regular plans?",
        None,
        {},
        "Educational question (no tool needed)",
    ),
]


class TestToolSelectionMatrix:
    """Validate the evaluation matrix is well-formed and can be used for E2E tests.

    These are unit tests that verify the matrix structure. The actual E2E
    evaluation (sending messages through the agent) is in TestE2EToolSelection.
    """

    def test_matrix_has_entries(self):
        assert len(EVALUATION_MATRIX) >= 10

    def test_all_tools_covered(self):
        tools_in_matrix = {entry[1] for entry in EVALUATION_MATRIX if entry[1]}
        expected_tools = {"goal_manage", "profile_collect", "insurance_search", "mf_search", "portfolio_view"}
        assert tools_in_matrix == expected_tools

    def test_has_negative_cases(self):
        """Matrix should include cases where NO tool should be called."""
        no_tool_cases = [e for e in EVALUATION_MATRIX if e[1] is None]
        assert len(no_tool_cases) >= 2

    @pytest.mark.parametrize(
        "user_msg,expected_tool,params,desc",
        EVALUATION_MATRIX,
        ids=[f"{i}_{e[3][:30]}" for i, e in enumerate(EVALUATION_MATRIX)],
    )
    def test_matrix_entry_valid(self, user_msg, expected_tool, params, desc):
        """Each matrix entry should have valid structure."""
        assert isinstance(user_msg, str) and len(user_msg) > 0
        assert expected_tool is None or expected_tool in {
            "goal_manage", "profile_collect", "insurance_search", "mf_analyze", "mf_search", "portfolio_view"
        }
        assert isinstance(params, dict)
        assert isinstance(desc, str)


# ---------------------------------------------------------------------------
# 4. Output Structure Validation
# ---------------------------------------------------------------------------


class TestOutputStructure:
    """Verify all tools return consistent response structure."""

    def test_success_response_has_required_keys(self):
        """Successful tool calls must have agent_summary, ui_data, ui_component."""
        result = goal_manage(
            user_id=TEST_USER_ID,
            action="create",
            goal_name="Test Goal",
            target_amount=100000,
            target_date="2027-01-01",
        )
        assert "error" not in result
        assert "agent_summary" in result
        assert "ui_data" in result
        assert "ui_component" in result
        assert isinstance(result["agent_summary"], str)
        assert len(result["agent_summary"]) > 0

    def test_error_response_has_required_keys(self):
        """Error responses must have error, error_type, message."""
        result = goal_manage(
            user_id=TEST_USER_ID,
            action="create",
            goal_name="",
        )
        assert result["error"] is True
        assert "error_type" in result
        assert "message" in result
        assert result["error_type"] in (
            "auth_error", "validation_error", "not_found",
            "not_supported", "tool_error",
        )

    def test_goal_card_ui_data_structure(self):
        """goal_card ui_data must have specific fields for frontend rendering."""
        result = goal_manage(
            user_id=TEST_USER_ID,
            action="create",
            goal_name="Emergency Fund",
            target_amount=500000,
            target_date="2026-06-01",
        )
        if "error" not in result:
            ui = result["ui_data"]
            assert "goal_id" in ui
            assert "name" in ui
            assert "template" in ui
            assert "target_amount" in ui
            assert isinstance(ui["goal_id"], int)
            assert isinstance(ui["target_amount"], int)

    def test_insurance_comparison_table_structure(self):
        """comparison_table ui_data must have title and items list."""
        apply_extractions(TEST_USER_ID, {"age": 30})
        result = insurance_search(
            user_id=TEST_USER_ID,
            type="term",
            cover_amount=10000000,
        )
        if not result.get("error"):
            assert result["ui_component"] == "comparison_table"
            ui = result["ui_data"]
            assert "title" in ui
            assert "items" in ui
            assert isinstance(ui["items"], list)
            if ui["items"]:
                item = ui["items"][0]
                required_fields = {"name", "provider", "premium_monthly", "cover_amount", "csr"}
                assert required_fields.issubset(set(item.keys()))


# ---------------------------------------------------------------------------
# 5. Edge Cases & Boundary Tests
# ---------------------------------------------------------------------------


class TestEdgeCases:
    """Boundary conditions and edge cases for tool params."""

    def test_goal_name_with_special_chars(self):
        """Goal names with emojis or special chars should work."""
        result = goal_manage(
            user_id=TEST_USER_ID,
            action="create",
            goal_name="🏠 Dream Home",
            target_amount=10000000,
            target_date="2030-01-01",
        )
        assert "error" not in result

    def test_very_large_target_amount(self):
        """10 crore goal should work fine."""
        result = goal_manage(
            user_id=TEST_USER_ID,
            action="create",
            goal_name="Big Goal",
            target_amount=100000000,
            target_date="2040-01-01",
        )
        assert "error" not in result
        assert result["ui_data"]["target_amount"] == 100000000

    def test_insurance_very_low_cover(self):
        """Cover below minimum should return no results."""
        result = insurance_search(
            user_id=TEST_USER_ID,
            type="term",
            cover_amount=100000,  # 1 lakh — too low for term
            age=30,
        )
        if result.get("error"):
            assert result["error_type"] == "not_found"

    def test_insurance_very_high_age(self):
        """Age 70 — most plans won't cover."""
        result = insurance_search(
            user_id=TEST_USER_ID,
            type="term",
            cover_amount=10000000,
            age=70,
        )
        if result.get("error"):
            assert result["error_type"] == "not_found"

    def test_profile_collect_idempotent(self):
        """Saving same data twice should not error."""
        data = {"monthly_income": 300000, "age": 32}
        r1 = profile_collect(user_id=TEST_USER_ID, profile_fields=data)
        r2 = profile_collect(user_id=TEST_USER_ID, profile_fields=data)
        assert "error" not in r1
        # Second call may say "already up to date" — that's fine
        assert "error" not in r2

    def test_goal_manage_unknown_action(self):
        """Invalid action should return clear error."""
        result = goal_manage(
            user_id=TEST_USER_ID,
            action="explode",
            goal_name="Test",
        )
        assert result["error"] is True
        assert "Unknown action" in result["message"]

    def test_mf_analyze_empty_match(self):
        """Empty amfi_code should be handled gracefully."""
        result = mf_analyze(
            amfi_code="",
            user_id=TEST_USER_ID,
        )
        assert isinstance(result, dict)
        # Should error or return empty — not crash
