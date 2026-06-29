"""Tests for MCP tax tools — verifies all six tools work end-to-end.

Uses a temp SQLite DB so tests don't pollute real data.
Run: cd src && .venv/bin/pytest tests/mcp_server/test_tax_tools.py -v
"""

import os
import tempfile

import pytest

# Point DB at a temp file before any finagent imports
_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
os.environ["FINAGENT_DB_PATH"] = _tmp_db.name
_tmp_db.close()

from finagent.storage.database import get_engine, Base
from finagent.storage.models import TaxFilingRecord, TaxDocumentRecord  # noqa: F401

# Create tables in temp DB
engine = get_engine()
Base.metadata.create_all(engine)

from finagent.mcp_server.tools.tax_tools import (
    tax_filing_start,
    tax_parse_document,
    tax_update_filing,
    tax_compute,
    tax_check_deductions,
    tax_generate_itr,
    tax_confirm_section,
    tax_get_schema,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

USER_ID = 42
AY = "2026-27"


def _confirm_all_sections(user_id: int = USER_ID, ay: str = AY):
    """Helper: confirm all non-zero sections so tax_generate_itr can proceed."""
    from finagent.storage.tax_ops import get_tax_filing
    from finagent.models.tax import get_non_zero_fields_for_section

    filing = get_tax_filing(user_id, ay)
    if not filing:
        return

    for section in filing.get_non_zero_sections():
        # Build minimal valid judgements for all non-zero fields
        fields = get_non_zero_fields_for_section(filing, section)
        judgements = [
            {"field": f, "verdict": "matches_source", "source": "form_16"}
            for f in fields
        ]
        tax_confirm_section(
            user_id=user_id,
            section=section,
            judgements=judgements,
            summary=f"Test confirmation for {section}.",
            assessment_year=ay,
        )

    # Personal info (PAN/address/bank) — confirmed AND valid values, since the
    # CBDT validator (run at ITR generation) requires real PAN/Aadhaar/bank.
    from finagent.storage.tax_ops import get_tax_filing as _get, save_tax_filing as _save
    filing = _get(user_id, ay)
    if filing:
        pi = filing.personal_info
        pi.name, pi.pan, pi.aadhaar, pi.dob = "Asha Verma", "ABCDE1234F", "123456789012", "1990-01-01"
        pi.address, pi.city, pi.state, pi.pin_code = "12 MG Road", "Bengaluru", "Karnataka", "560038"
        pi.bank_name, pi.bank_account, pi.bank_ifsc = "HDFC Bank", "50100123456789", "HDFC0001234"
        pi.confirmed_sections = ["identity", "address", "bank"]
        _save(filing)


@pytest.fixture(autouse=True)
def _clean_db():
    """Wipe tax tables between tests."""
    from finagent.storage.database import get_session
    with get_session() as db:
        db.query(TaxDocumentRecord).delete()
        db.query(TaxFilingRecord).delete()
        db.commit()
    yield


# ---------------------------------------------------------------------------
# Tool 1: tax_filing_start
# ---------------------------------------------------------------------------


class TestTaxFilingStart:
    def test_creates_new_filing(self):
        result = tax_filing_start(user_id=USER_ID, assessment_year=AY)
        assert "agent_summary" in result
        assert "ui_data" in result
        assert "ui_component" in result
        assert result["ui_component"] == "tax_filing_start"
        assert result["ui_data"]["status"] == "draft"
        assert result["ui_data"]["assessment_year"] == AY
        assert "Form 16" in result["agent_summary"]

    def test_returns_existing_if_in_progress(self):
        # Create a filing first
        tax_filing_start(user_id=USER_ID, assessment_year=AY)
        # Update its status to something beyond draft
        from finagent.storage.tax_ops import update_filing_status
        update_filing_status(USER_ID, AY, "computed")
        # Now start again — should detect existing
        result = tax_filing_start(user_id=USER_ID, assessment_year=AY)
        assert "already have a filing" in result["agent_summary"]
        assert result["ui_data"]["status"] == "computed"

    def test_auth_rejects_invalid_user(self):
        result = tax_filing_start(user_id=-1)
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_auth_rejects_missing_user(self):
        result = tax_filing_start(user_id=None)
        assert result["error"] is True
        assert result["error_type"] == "auth_error"


# ---------------------------------------------------------------------------
# Tool 3: tax_update_filing
# ---------------------------------------------------------------------------


class TestTaxManualInput:
    def test_accepts_interest_values(self):
        # Start a filing first
        tax_filing_start(user_id=USER_ID, assessment_year=AY)
        result = tax_update_filing(
            user_id=USER_ID,
            input_type="interest",
            values={"savings_interest": 12400, "fd_interest": 38000},
            assessment_year=AY,
        )
        assert "agent_summary" in result
        assert "Recorded" in result["agent_summary"]
        assert result["ui_data"]["input_type"] == "interest"
        assert result["ui_data"]["status"] == "accepted"

    def test_accepts_capital_gains(self):
        tax_filing_start(user_id=USER_ID, assessment_year=AY)
        result = tax_update_filing(
            user_id=USER_ID,
            input_type="capital_gains",
            values={"equity_ltcg": 120000, "equity_stcg": 45000},
            assessment_year=AY,
        )
        assert result["ui_data"]["status"] == "accepted"

    def test_accepts_deductions(self):
        tax_filing_start(user_id=USER_ID, assessment_year=AY)
        result = tax_update_filing(
            user_id=USER_ID,
            input_type="deductions",
            values={"ppf": 50000, "elss": 100000, "nps": 50000},
            assessment_year=AY,
        )
        assert result["ui_data"]["status"] == "accepted"

    def test_accepts_rent(self):
        tax_filing_start(user_id=USER_ID, assessment_year=AY)
        result = tax_update_filing(
            user_id=USER_ID,
            input_type="rent",
            values={"monthly_rent": 25000},
            assessment_year=AY,
        )
        assert result["ui_data"]["status"] == "accepted"

    def test_rejects_invalid_input_type(self):
        result = tax_update_filing(
            user_id=USER_ID,
            input_type="invalid_type",
            values={"x": 1},
        )
        assert result["error"] is True
        assert result["error_type"] == "validation_error"

    def test_rejects_empty_values(self):
        result = tax_update_filing(
            user_id=USER_ID,
            input_type="interest",
            values={},
        )
        assert result["error"] is True

    def test_persists_to_filing(self):
        """Manual input should be persisted in the filing's data."""
        tax_filing_start(user_id=USER_ID, assessment_year=AY)
        tax_update_filing(
            user_id=USER_ID,
            input_type="interest",
            values={"fd_interest": 50000},
            assessment_year=AY,
        )
        from finagent.storage.tax_ops import get_tax_filing
        filing = get_tax_filing(USER_ID, AY)
        assert filing is not None
        assert filing.interest_income.fd_interest == 50000

    def test_accepts_foreign_assets_single_account(self):
        """Foreign assets with one custodial account should persist correctly."""
        tax_filing_start(user_id=USER_ID, assessment_year=AY)
        result = tax_update_filing(
            user_id=USER_ID,
            input_type="foreign_assets",
            values={
                "custodial_accounts": [{
                    "institution_name": "Vested",
                    "country_name": "United States",
                    "country_code": "US",
                    "account_number": "DW12345",
                    "peak_balance": 500000,
                    "closing_balance": 450000,
                }]
            },
            assessment_year=AY,
        )
        assert "agent_summary" in result
        assert result["ui_data"]["status"] == "accepted"
        # Verify persistence
        from finagent.storage.tax_ops import get_tax_filing
        filing = get_tax_filing(USER_ID, AY)
        assert filing is not None
        assert len(filing.foreign_assets.custodial_accounts) == 1
        assert filing.foreign_assets.custodial_accounts[0].institution_name == "Vested"
        assert filing.foreign_assets.custodial_accounts[0].peak_balance == 500000
        assert filing.foreign_assets.custodial_accounts[0].closing_balance == 450000

    def test_accepts_foreign_assets_multiple_accounts(self):
        """Foreign assets with multiple brokers should all persist."""
        tax_filing_start(user_id=USER_ID, assessment_year=AY)
        result = tax_update_filing(
            user_id=USER_ID,
            input_type="foreign_assets",
            values={
                "custodial_accounts": [
                    {
                        "institution_name": "Vested",
                        "country_name": "United States",
                        "country_code": "US",
                        "account_number": "DW12345",
                        "peak_balance": 500000,
                        "closing_balance": 450000,
                    },
                    {
                        "institution_name": "Interactive Brokers",
                        "country_name": "United States",
                        "country_code": "US",
                        "account_number": "U9876543",
                        "peak_balance": 2000000,
                        "closing_balance": 1800000,
                    },
                ]
            },
            assessment_year=AY,
        )
        assert result["ui_data"]["status"] == "accepted"
        from finagent.storage.tax_ops import get_tax_filing
        filing = get_tax_filing(USER_ID, AY)
        assert len(filing.foreign_assets.custodial_accounts) == 2
        assert filing.foreign_assets.custodial_accounts[1].institution_name == "Interactive Brokers"
        assert filing.foreign_assets.custodial_accounts[1].peak_balance == 2000000

    def test_accepts_foreign_assets_bank_accounts(self):
        """Foreign bank accounts (not brokerage) should also persist."""
        tax_filing_start(user_id=USER_ID, assessment_year=AY)
        result = tax_update_filing(
            user_id=USER_ID,
            input_type="foreign_assets",
            values={
                "bank_accounts": [{
                    "bank_name": "Chase Bank",
                    "country_name": "United States",
                    "country_code": "US",
                    "account_number": "123456789",
                    "peak_balance": 300000,
                    "closing_balance": 250000,
                    "interest_accrued": 5000,
                }]
            },
            assessment_year=AY,
        )
        assert result["ui_data"]["status"] == "accepted"
        from finagent.storage.tax_ops import get_tax_filing
        filing = get_tax_filing(USER_ID, AY)
        assert len(filing.foreign_assets.bank_accounts) == 1
        assert filing.foreign_assets.bank_accounts[0].bank_name == "Chase Bank"
        assert filing.foreign_assets.bank_accounts[0].interest_accrued == 5000

    def test_foreign_assets_replaces_previous(self):
        """Updating foreign_assets should replace the entire structure, not append."""
        tax_filing_start(user_id=USER_ID, assessment_year=AY)
        # First update: one account
        tax_update_filing(
            user_id=USER_ID,
            input_type="foreign_assets",
            values={"custodial_accounts": [{"institution_name": "Vested", "country_code": "US"}]},
            assessment_year=AY,
        )
        # Second update: different account
        tax_update_filing(
            user_id=USER_ID,
            input_type="foreign_assets",
            values={"custodial_accounts": [{"institution_name": "IBKR", "country_code": "US"}]},
            assessment_year=AY,
        )
        from finagent.storage.tax_ops import get_tax_filing
        filing = get_tax_filing(USER_ID, AY)
        # Should be replaced, not appended
        assert len(filing.foreign_assets.custodial_accounts) == 1
        assert filing.foreign_assets.custodial_accounts[0].institution_name == "IBKR"


# ---------------------------------------------------------------------------
# Tool 4: tax_compute
# ---------------------------------------------------------------------------


class TestTaxCompute:
    def test_requires_existing_filing(self):
        result = tax_compute(user_id=USER_ID, assessment_year=AY)
        assert result["error"] is True
        assert "No tax filing found" in result["message"]

    def test_computes_regime_comparison(self):
        """Start a filing, add salary data manually, then compute."""
        tax_filing_start(user_id=USER_ID, assessment_year=AY)

        # Manually set salary data via storage
        from finagent.storage.tax_ops import get_tax_filing, save_tax_filing
        filing = get_tax_filing(USER_ID, AY)
        filing.salary.gross_salary = 1000000
        filing.salary.tds_deducted = 80000
        filing.deductions.epf_contribution = 96000
        filing.deductions.ppf_contribution = 54000
        save_tax_filing(filing)

        result = tax_compute(user_id=USER_ID, assessment_year=AY)
        assert "agent_summary" in result
        assert result["ui_component"] == "tax_regime_comparison"
        assert result["ui_data"]["status"] == "computed"
        assert result["ui_data"]["regime_comparison"]["old_regime"] is not None
        assert result["ui_data"]["regime_comparison"]["new_regime"] is not None
        assert result["ui_data"]["recommended_regime"] in ("old", "new")
        assert result["ui_data"]["itr_form"] in ("ITR-1", "ITR-2")

    def test_includes_disclaimer(self):
        tax_filing_start(user_id=USER_ID, assessment_year=AY)
        from finagent.storage.tax_ops import get_tax_filing, save_tax_filing
        filing = get_tax_filing(USER_ID, AY)
        filing.salary.gross_salary = 500000
        save_tax_filing(filing)

        result = tax_compute(user_id=USER_ID, assessment_year=AY)
        assert "not professional tax advice" in result["agent_summary"]


# ---------------------------------------------------------------------------
# Tool 5: tax_check_deductions
# ---------------------------------------------------------------------------


class TestTaxCheckDeductions:
    def test_requires_existing_filing(self):
        result = tax_check_deductions(user_id=USER_ID, assessment_year=AY)
        assert result["error"] is True

    def test_identifies_unused_deductions(self):
        tax_filing_start(user_id=USER_ID, assessment_year=AY)
        from finagent.storage.tax_ops import get_tax_filing, save_tax_filing
        filing = get_tax_filing(USER_ID, AY)
        filing.salary.gross_salary = 1500000
        # Only partial 80C used
        filing.deductions.epf_contribution = 50000
        save_tax_filing(filing)

        # Need to compute first to have regime data
        tax_compute(user_id=USER_ID, assessment_year=AY)

        result = tax_check_deductions(user_id=USER_ID, assessment_year=AY)
        assert "agent_summary" in result
        assert result["ui_component"] == "tax_deduction_optimizer"
        assert len(result["ui_data"]["opportunities"]) > 0
        # 80C should show a gap (150000 - 50000 = 100000)
        sec_80c = next(
            (o for o in result["ui_data"]["opportunities"] if o["section"] == "80C"),
            None,
        )
        assert sec_80c is not None
        assert sec_80c["gap"] == 100000

    def test_no_opportunities_when_maxed(self):
        tax_filing_start(user_id=USER_ID, assessment_year=AY)
        from finagent.storage.tax_ops import get_tax_filing, save_tax_filing
        filing = get_tax_filing(USER_ID, AY)
        filing.salary.gross_salary = 1000000
        filing.deductions.epf_contribution = 150000  # maxed 80C
        filing.deductions.nps_additional = 50000  # maxed 80CCD(1B)
        filing.deductions.self_premium = 25000  # maxed 80D self
        filing.deductions.parents_premium = 25000  # maxed 80D parents
        save_tax_filing(filing)

        tax_compute(user_id=USER_ID, assessment_year=AY)
        result = tax_check_deductions(user_id=USER_ID, assessment_year=AY)
        assert "maximized" in result["agent_summary"]


# ---------------------------------------------------------------------------
# Tool 6: tax_generate_itr
# ---------------------------------------------------------------------------


class TestTaxGenerateItr:
    def test_requires_existing_filing(self):
        result = tax_generate_itr(user_id=USER_ID, assessment_year=AY)
        assert result["error"] is True

    def test_requires_computed_status(self):
        tax_filing_start(user_id=USER_ID, assessment_year=AY)
        result = tax_generate_itr(user_id=USER_ID, assessment_year=AY)
        assert result["error"] is True
        assert "tax_compute" in result["message"]

    def test_generates_itr_after_compute(self):
        tax_filing_start(user_id=USER_ID, assessment_year=AY)
        from finagent.storage.tax_ops import get_tax_filing, save_tax_filing
        filing = get_tax_filing(USER_ID, AY)
        filing.salary.gross_salary = 1000000
        filing.salary.tds_deducted = 80000
        save_tax_filing(filing)

        tax_compute(user_id=USER_ID, assessment_year=AY)

        # Must confirm all sections before generating ITR
        _confirm_all_sections()

        result = tax_generate_itr(user_id=USER_ID, assessment_year=AY)

        assert "agent_summary" in result
        assert result["ui_component"] == "tax_itr_download"
        assert result["ui_data"]["status"] == "exported"
        assert "/tax/itr-json/" in result["ui_data"]["download_path"]
        # Should have filing instructions
        assert len(result["ui_data"]["filing_instructions"]) >= 5


# ---------------------------------------------------------------------------
# Tool 2: tax_parse_document
# ---------------------------------------------------------------------------


class TestTaxParseDocument:
    def test_rejects_nonexistent_file(self):
        result = tax_parse_document(
            user_id=USER_ID,
            file_path="/nonexistent/file.pdf",
        )
        assert result["error"] is True
        assert "File not found" in result["message"]

    def test_handles_unrecognized_file(self):
        # Create a temp file that no connector can handle
        with tempfile.NamedTemporaryFile(
            suffix=".txt", delete=False, mode="w"
        ) as f:
            f.write("random text content")
            tmp_path = f.name

        try:
            result = tax_parse_document(
                user_id=USER_ID,
                file_path=tmp_path,
            )
            # Should get a parse error or document_error UI
            assert (
                result.get("ui_component") == "tax_document_error"
                or result.get("error") is True
            )
        finally:
            os.unlink(tmp_path)

    def test_auth_rejects_invalid_user(self):
        result = tax_parse_document(user_id=-1, file_path="/tmp/x.pdf")
        assert result["error"] is True
        assert result["error_type"] == "auth_error"


# ---------------------------------------------------------------------------
# Tool 8: tax_confirm_section — Pydantic-validated inputs (Stage 2)
# ---------------------------------------------------------------------------


class TestTaxConfirmSectionValidation:
    """Boundary validation now runs through SectionConfirmInput (tax/contracts.py)."""

    def _j(self):
        return [{"field": "gross_salary", "verdict": "matches_source", "source": "form_16"}]

    def test_rejects_unknown_section(self):
        r = tax_confirm_section(user_id=USER_ID, section="bogus", judgements=self._j(), summary="x")
        assert r["error"] is True and r["error_type"] == "validation_error"

    def test_rejects_bad_verdict(self):
        r = tax_confirm_section(
            user_id=USER_ID, section="salary",
            judgements=[{"field": "gross_salary", "verdict": "nope"}], summary="x",
        )
        assert r["error"] is True and r["error_type"] == "validation_error"

    def test_rejects_flagged_without_note(self):
        r = tax_confirm_section(
            user_id=USER_ID, section="salary",
            judgements=[{"field": "gross_salary", "verdict": "flagged"}], summary="x",
        )
        assert r["error"] is True and r["error_type"] == "validation_error"

    def test_rejects_empty_summary(self):
        r = tax_confirm_section(user_id=USER_ID, section="salary", judgements=self._j(), summary="   ")
        assert r["error"] is True and r["error_type"] == "validation_error"


# ---------------------------------------------------------------------------
# Tool: tax_get_schema (P6 — schema awareness on the main server)
# ---------------------------------------------------------------------------


class TestTaxGetSchema:
    def test_returns_full_schema(self):
        r = tax_get_schema(user_id=USER_ID, assessment_year=AY)
        assert r["ui_component"] == "tax_schema"
        ids = {s["section"] for s in r["ui_data"]["sections"]}
        assert {"salary", "interest", "capgains", "deductions", "tds"} <= ids

    def test_scoped_to_one_section(self):
        r = tax_get_schema(user_id=USER_ID, assessment_year=AY, section="salary")
        assert r["ui_data"]["section"] == "salary"

    def test_auth_rejected(self):
        r = tax_get_schema(user_id=-1)
        assert r["error"] is True and r["error_type"] == "auth_error"


# ---------------------------------------------------------------------------
# Integration: Full filing flow
# ---------------------------------------------------------------------------


class TestFullFilingFlow:
    """End-to-end flow: start → manual input → compute → check deductions → generate."""

    def test_full_flow(self):
        # Step 1: Start filing
        r = tax_filing_start(user_id=USER_ID, assessment_year=AY)
        assert r["ui_data"]["status"] == "draft"

        # Step 2: Enter salary data directly (simulating Form 16 parse)
        from finagent.storage.tax_ops import get_tax_filing, save_tax_filing
        filing = get_tax_filing(USER_ID, AY)
        filing.salary.gross_salary = 1800000
        filing.salary.employer_name = "Tech Corp India"
        filing.salary.tds_deducted = 180000
        filing.deductions.epf_contribution = 96000
        filing.deductions.ppf_contribution = 54000
        save_tax_filing(filing)

        # Step 3: Add bank interest manually
        r = tax_update_filing(
            user_id=USER_ID,
            input_type="interest",
            values={"savings_interest": 12400, "fd_interest": 38000},
            assessment_year=AY,
        )
        assert r["ui_data"]["status"] == "accepted"

        # Step 4: Add capital gains manually
        r = tax_update_filing(
            user_id=USER_ID,
            input_type="capital_gains",
            values={"equity_ltcg": 42000, "equity_stcg": 8200},
            assessment_year=AY,
        )
        assert r["ui_data"]["status"] == "accepted"

        # Step 5: Compute
        r = tax_compute(user_id=USER_ID, assessment_year=AY)
        assert r["ui_data"]["status"] == "computed"
        assert r["ui_data"]["recommended_regime"] in ("old", "new")
        assert r["ui_data"]["itr_form"] == "ITR-2"  # has capital gains

        # Step 6: Check deductions
        r = tax_check_deductions(user_id=USER_ID, assessment_year=AY)
        assert r["ui_component"] == "tax_deduction_optimizer"

        # Step 6.5: Confirm all sections (required before ITR generation)
        _confirm_all_sections()

        # Step 7: Generate ITR.
        # The data is confirmed and the gate passes, so generation RUNS the full
        # CBDT validation pipeline. The ITR-2 builder is not yet portal-schema
        # complete (missing ScheduleCYLA/BFLA, PartB-TI, full ScheduleS/OS/CG,
        # Schedule112A detail rows, etc.), so the strict validator correctly
        # blocks export. This asserts the validator guards an incomplete build —
        # ITR-2 builder completeness is tracked separately.
        r = tax_generate_itr(user_id=USER_ID, assessment_year=AY)
        assert r["ui_data"]["status"] == "schema_validation_failed"
        assert r["ui_component"] == "tax_validation_errors"
        assert len(r["ui_data"]["errors"]) > 0
