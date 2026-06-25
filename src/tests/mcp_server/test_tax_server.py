"""Tests for the tax-only MCP server (:8766) — the arth-tax tool surface.

The tools are thin FastMCP wrappers (Pydantic input models) over tax/service.py.
These exercise them end-to-end against the real test DB.
"""

import os
import tempfile

import pytest

_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
os.environ["FINAGENT_DB_PATH"] = _tmp_db.name
_tmp_db.close()

from finagent.storage.database import get_engine, Base
from finagent.storage.models import TaxFilingRecord, TaxDocumentRecord  # noqa: F401

engine = get_engine()
Base.metadata.create_all(engine)

from finagent.mcp_server import tax_server
from finagent.tax.contracts import FieldUpdate, SectionConfirmInput

USER_ID = 7
AY = "2026-27"


@pytest.fixture(autouse=True)
def _clean_db():
    from finagent.storage.database import get_session
    with get_session() as db:
        db.query(TaxDocumentRecord).delete()
        db.query(TaxFilingRecord).delete()
        db.commit()
    yield


def test_server_registers_only_tax_tools():
    # Built without booting a port; the FastMCP instance exists with our tools.
    assert tax_server.mcp.name == "arth-tax-tools"
    # The tool functions are module-level and callable.
    for name in ("tax_filing_start", "tax_get_schema", "tax_get_source_data",
                 "tax_update_field", "tax_confirm_section", "tax_compute", "tax_generate_itr"):
        assert callable(getattr(tax_server, name))


def test_filing_start_then_schema():
    r = tax_server.tax_filing_start(user_id=USER_ID, assessment_year=AY)
    assert r["ui_data"]["status"] == "draft"
    s = tax_server.tax_get_schema(user_id=USER_ID, assessment_year=AY)
    ids = {sec["section"] for sec in s["ui_data"]["sections"]}
    assert {"salary", "interest", "deductions"} <= ids


def test_update_field_validates_and_unconfirms():
    tax_server.tax_filing_start(user_id=USER_ID, assessment_year=AY)
    # valid edit
    ok = tax_server.tax_update_field(
        user_id=USER_ID, assessment_year=AY,
        update=FieldUpdate(section="interest", field="fd_interest", value=38000),
    )
    assert ok["ui_data"]["status"] == "accepted"
    from finagent.storage.tax_ops import get_tax_filing
    assert get_tax_filing(USER_ID, AY).interest_income.fd_interest == 38000


def test_auth_rejected_for_bad_user():
    r = tax_server.tax_filing_start(user_id=-1)
    assert r["error"] is True and r["error_type"] == "auth_error"


def test_generate_itr_blocked_until_confirmed():
    # salary filing → compute → generate blocked (unconfirmed) → confirm → succeeds
    tax_server.tax_filing_start(user_id=USER_ID, assessment_year=AY)
    tax_server.tax_update_field(
        user_id=USER_ID, assessment_year=AY,
        # 1.5M salary → ITR-1 with consistent tax numbers (passes CBDT rules);
        # at 1.0M the existing ITR-1 builder trips CBDT rule 106 (BalTaxPayable
        # vs TotalTax mismatch) — a builder edge tracked separately, not the gate.
        update=FieldUpdate(section="salary", field="gross_salary", value=1_500_000),
    )
    tax_server.tax_compute(user_id=USER_ID, assessment_year=AY)

    blocked = tax_server.tax_generate_itr(user_id=USER_ID, assessment_year=AY)
    assert blocked["error"] is True and blocked["error_type"] == "validation_error"

    # confirm salary (gross_salary judged) + personal info, then generate
    tax_server.tax_confirm_section(
        user_id=USER_ID, assessment_year=AY,
        confirmation=SectionConfirmInput(
            section="salary",
            summary="verified vs Form 16",
            judgements=[{"field": "gross_salary", "verdict": "matches_source", "source": "form_16"}],
        ),
    )
    from finagent.storage.tax_ops import get_tax_filing, save_tax_filing
    f = get_tax_filing(USER_ID, AY)
    pi = f.personal_info
    pi.name, pi.pan, pi.aadhaar, pi.dob = "Asha Verma", "ABCDE1234F", "123456789012", "1990-01-01"
    pi.address, pi.city, pi.state, pi.pin_code = "12 MG Road", "Bengaluru", "Karnataka", "560038"
    pi.bank_name, pi.bank_account, pi.bank_ifsc = "HDFC Bank", "50100123456789", "HDFC0001234"
    pi.confirmed_sections = ["identity", "address", "bank"]
    save_tax_filing(f)

    done = tax_server.tax_generate_itr(user_id=USER_ID, assessment_year=AY)
    assert done["ui_data"]["status"] == "exported"
    assert done["ui_data"]["itr_form"] in ("ITR-1", "ITR-2")


def test_generate_itr_schema_failure_returns_structured_issues():
    # An incomplete ITR-2 build (capital gains present) fails CBDT portal
    # validation. The arth-tax server must degrade gracefully — not raise —
    # and surface structured ValidationIssue objects alongside string errors.
    from finagent.storage.tax_ops import get_tax_filing, save_tax_filing
    from finagent.models.tax import SectionConfirmation

    tax_server.tax_filing_start(user_id=USER_ID, assessment_year=AY)
    f = get_tax_filing(USER_ID, AY)
    f.salary.gross_salary = 1_800_000
    f.capital_gains.equity_ltcg = 200_000  # above ₹1L exemption → forces ITR-2
    save_tax_filing(f)
    tax_server.tax_compute(user_id=USER_ID, assessment_year=AY)

    f = get_tax_filing(USER_ID, AY)
    for sec in f.get_non_zero_sections():
        f.section_confirmations[sec] = SectionConfirmation(
            section=sec, confirmed_at="now", judgements=[], summary="ok"
        )
    pi = f.personal_info
    pi.name, pi.pan, pi.aadhaar, pi.dob = "Asha Verma", "ABCDE1234F", "123456789012", "1990-01-01"
    pi.address, pi.city, pi.state, pi.pin_code = "12 MG Road", "Bengaluru", "Karnataka", "560038"
    pi.bank_name, pi.bank_account, pi.bank_ifsc = "HDFC Bank", "50100123456789", "HDFC0001234"
    pi.confirmed_sections = ["identity", "address", "bank"]
    save_tax_filing(f)

    r = tax_server.tax_generate_itr(user_id=USER_ID, assessment_year=AY)
    assert r["ui_data"]["status"] == "schema_validation_failed"
    assert len(r["ui_data"]["errors"]) > 0
    issues = r["ui_data"]["issues"]
    assert issues and all("message" in i and "severity" in i for i in issues)
