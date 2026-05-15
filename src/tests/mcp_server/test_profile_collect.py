"""Unit test: profile_collect MCP tool — persist structured profile data.

Uses the shared test_db fixture from conftest.py (autouse) which provides
a fresh SQLite file-based DB with Alembic migrations applied.

Validates: Requirement 5.3, 5.5, 16.1, 16.5
"""
import os
import pytest

from finagent.storage import load_profile, load_assets, save_profile
from finagent.agent.hmac_envelope import make_envelope
from finagent.mcp_server.tools.profile_collect import profile_collect
from finagent.models.profile import UserProfile

# The conftest test_db fixture creates user_id=1 (via get_or_create_user).
TEST_USER_ID = 1


@pytest.fixture(autouse=True)
def set_mcp_secret(monkeypatch):
    """Ensure ARTH_MCP_SECRET is set for HMAC envelope operations."""
    monkeypatch.setenv("ARTH_MCP_SECRET", "test-secret-at-least-16-bytes!!")


def _envelope(user_id=TEST_USER_ID, conversation_id=1):
    secret = os.environ["ARTH_MCP_SECRET"].encode()
    return make_envelope(secret, user_id, conversation_id)


class TestProfileCollectScalarFields:
    """Test persisting scalar profile fields (income, age, etc.)."""

    def test_save_basic_profile_fields(self):
        result = profile_collect(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            profile_fields={
                "monthly_income": 285000,
                "age": 30,
                "occupation": "Software Engineer",
                "marital_status": "married",
            },
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert "Profile updated" in result["agent_summary"]
        assert result["ui_data"] is None
        assert result["ui_component"] is None

        # Verify persisted
        profile = load_profile(TEST_USER_ID)
        assert profile.monthly_income == 285000
        assert profile.age == 30
        assert profile.occupation == "Software Engineer"

    def test_save_expense_fields(self):
        result = profile_collect(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            profile_fields={
                "total_monthly_expenses": 120000,
                "rent": 40000,
                "emis": 25000,
            },
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert "Profile updated" in result["agent_summary"]

        profile = load_profile(TEST_USER_ID)
        assert profile.total_monthly_expenses == 120000
        assert profile.rent == 40000

    def test_no_data_returns_error(self):
        result = profile_collect(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
        )
        assert result["error"] is True
        assert result["error_type"] == "validation_error"
        assert "No data provided" in result["message"]

    def test_empty_profile_fields_returns_error(self):
        result = profile_collect(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            profile_fields={},
        )
        assert result["error"] is True
        assert "No data provided" in result["message"]


class TestProfileCollectLoans:
    """Test persisting loan data."""

    def test_save_loans(self):
        result = profile_collect(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            loans=[
                {"loan_type": "home", "principal": 5000000, "rate": 8.5, "emi": 45000, "remaining_months": 180},
                {"loan_type": "car", "principal": 800000, "rate": 9.0, "emi": 18000, "remaining_months": 48},
            ],
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert "loan" in result["agent_summary"].lower()

        # Verify persisted
        loans = load_assets(TEST_USER_ID, "loan")
        assert len(loans) == 2
        assert loans[0]["loan_type"] == "home"
        assert loans[1]["loan_type"] == "car"


class TestProfileCollectCardMode:
    """Test card_type mode for specific asset types."""

    def test_save_fd_card(self):
        result = profile_collect(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            card_type="fd",
            assets=[{"bank": "SBI", "amount": 500000, "rate": 7.1, "maturity": "2026-06"}],
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert result["ui_component"] == "profile_card_saved"
        assert result["ui_data"]["card_type"] == "fd"

        # Verify persisted
        fds = load_assets(TEST_USER_ID, "fd")
        assert len(fds) == 1
        assert fds[0]["bank"] == "SBI"
        assert fds[0]["amount"] == 500000

    def test_save_gold_card(self):
        result = profile_collect(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            card_type="gold",
            assets=[{"type": "sgb", "value": 300000}],
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert result["ui_component"] == "profile_card_saved"

        gold = load_assets(TEST_USER_ID, "gold")
        assert len(gold) == 1
        assert gold[0]["type"] == "sgb"
        assert gold[0]["value"] == 300000

    def test_invalid_card_type(self):
        result = profile_collect(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            card_type="crypto",
            assets=[{"coin": "BTC", "amount": 1}],
        )
        assert result["error"] is True
        assert "Unknown card type" in result["message"]

    def test_card_type_alias_resolution(self):
        """Type aliases like 'pf' → 'epf_ppf' should resolve and save correctly."""
        result = profile_collect(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            card_type="pf",
            assets=[{"epf_balance": 800000}],
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert result["ui_component"] == "profile_card_saved"

        # Verify the data was persisted under the resolved type
        epf = load_assets(TEST_USER_ID, "epf_ppf")
        assert len(epf) == 1
        assert epf[0]["epf_balance"] == 800000


class TestProfileCollectAssets:
    """Test persisting assets via the assets list parameter."""

    def test_save_mf_sips_via_profile_fields(self):
        result = profile_collect(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            profile_fields={
                "mf_sips": [
                    {"scheme": "Parag Parikh Flexi Cap", "monthly_sip": 10000, "current_value": 250000},
                    {"scheme": "Axis Small Cap", "monthly_sip": 5000, "current_value": 80000},
                ],
            },
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert "MF SIP" in result["agent_summary"]

    def test_save_epf_ppf_via_profile_fields(self):
        result = profile_collect(
            envelope=_envelope(),
            user_id=TEST_USER_ID,
            profile_fields={
                "epf_balance": 1200000,
                "ppf_balance": 500000,
                "epf_contribution": 21600,
            },
        )
        assert "error" not in result, f"Unexpected error: {result}"
        assert "EPF/PPF" in result["agent_summary"]

        # Verify persisted
        epf = load_assets(TEST_USER_ID, "epf_ppf")
        assert len(epf) == 1
        assert epf[0]["epf_balance"] == 1200000
        assert epf[0]["ppf_balance"] == 500000


class TestProfileCollectAuth:
    """Test authentication enforcement."""

    def test_missing_envelope(self):
        result = profile_collect(
            envelope=None,
            user_id=TEST_USER_ID,
            profile_fields={"age": 30},
        )
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_wrong_user_id(self):
        result = profile_collect(
            envelope=_envelope(user_id=TEST_USER_ID),
            user_id=999,  # mismatch
            profile_fields={"age": 30},
        )
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_invalid_envelope_signature(self):
        env = _envelope()
        env["sig"] = "tampered-signature"
        result = profile_collect(
            envelope=env,
            user_id=TEST_USER_ID,
            profile_fields={"age": 30},
        )
        assert result["error"] is True
        assert result["error_type"] == "auth_error"


class TestProfileCollectNoLLM:
    """Verify the tool does NOT call any LLM (R16 #5)."""

    def test_no_llm_import_in_tool(self):
        """The profile_collect module must not import from finagent.llm."""
        import finagent.mcp_server.tools.profile_collect as mod
        source = open(mod.__file__).read()
        assert "from finagent.llm" not in source
        assert "import finagent.llm" not in source
        assert "get_provider" not in source
