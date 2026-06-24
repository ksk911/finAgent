"""Tests for the tax application service (finagent.tax.service).

The service is the single backend surface both REST and MCP adapt over. It
touches storage (DB), so it lives outside the pure-`tax/` folder (which no-ops
the DB fixture). Uses the repo-wide real test DB.
"""

import pytest

from finagent.storage import get_or_create_user
from finagent.storage.tax_ops import save_tax_filing, get_tax_filing
from finagent.models.tax import TaxFiling, SectionConfirmation
from finagent.tax import service
from finagent.tax.compute_engine.gate import UnconfirmedDataError


@pytest.fixture
def user_id():
    return get_or_create_user("svc-test-id", "svc@test.local", "Svc User")


def _save_salary_filing(uid: int, gross: float = 1_500_000) -> TaxFiling:
    f = TaxFiling(user_id=uid)
    f.salary.gross_salary = gross
    save_tax_filing(f)
    return f


def test_compute_filing_raises_when_no_filing(user_id):
    with pytest.raises(service.FilingNotFound):
        service.compute_filing(user_id, "2026-27")


def test_compute_filing_preview_computes_and_persists(user_id):
    _save_salary_filing(user_id)
    result = service.compute_filing(user_id, "2026-27", mode="preview")
    assert result.filing.old_regime is not None
    assert result.filing.new_regime is not None
    assert result.filing.status == "computed"
    assert result.filing.itr_form is not None


def test_compute_filing_final_blocks_unconfirmed(user_id):
    _save_salary_filing(user_id)
    with pytest.raises(UnconfirmedDataError):
        service.compute_filing(user_id, "2026-27", mode="final")


def test_compute_filing_final_succeeds_when_confirmed(user_id):
    f = _save_salary_filing(user_id)
    # confirm income (salary) + personal info, then persist
    f.section_confirmations["salary"] = SectionConfirmation(
        section="salary", confirmed_at="now", judgements=[], summary="ok"
    )
    f.personal_info.confirmed_sections = ["identity", "address", "bank"]
    save_tax_filing(f)
    result = service.compute_filing(user_id, "2026-27", mode="final")
    assert result.filing.recommended_regime is not None
    assert result.filing.status == "computed"


def _confirm_all(user_id):
    f = get_tax_filing(user_id, "2026-27")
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


def test_generate_itr_raises_when_no_filing(user_id):
    with pytest.raises(service.FilingNotFound):
        service.generate_itr(user_id, "2026-27")


def test_generate_itr_raises_when_not_computed(user_id):
    _save_salary_filing(user_id)  # status "draft"
    with pytest.raises(service.NotComputed):
        service.generate_itr(user_id, "2026-27")


def test_generate_itr_blocks_unconfirmed(user_id):
    _save_salary_filing(user_id)
    service.compute_filing(user_id, "2026-27")  # status computed, unconfirmed
    with pytest.raises(service.UnconfirmedSections):
        service.generate_itr(user_id, "2026-27")


def test_generate_itr_succeeds_when_confirmed(user_id):
    _save_salary_filing(user_id)
    service.compute_filing(user_id, "2026-27")
    _confirm_all(user_id)
    result = service.generate_itr(user_id, "2026-27")
    assert result.itr_form in ("ITR-1", "ITR-2")
    assert isinstance(result.itr_json, dict)
    assert result.download_path == "/tax/itr-json/2026-27"
