"""Simulated tax data builders for unit/integration tests.

Pure in-memory TaxFiling factories — no DB, no documents on disk. Keeps the
tax/ folder tests fast and deterministic.
"""

from __future__ import annotations

from finagent.models.tax import (
    TaxFiling,
    HousePropertyEntry,
    SectionConfirmation,
)


def salary_only(gross: float = 1_200_000, tds: float = 0.0) -> TaxFiling:
    f = TaxFiling(user_id=1)
    f.salary.gross_salary = gross
    f.salary.tds_deducted = tds
    f.tds_salary = tds
    f.determine_itr_form()
    return f


def all_heads() -> TaxFiling:
    """A filing touching most heads — exercises ITR-2 + many sections."""
    f = TaxFiling(user_id=1)
    f.salary.gross_salary = 1_800_000
    f.salary.tds_deducted = 250_000
    f.tds_salary = 250_000
    f.interest_income.savings_interest = 12_000
    f.interest_income.fd_interest = 60_000
    f.dividend_income.total = 25_000
    f.capital_gains.equity_stcg = 80_000
    f.capital_gains.equity_ltcg = 200_000
    f.capital_gains.fno_profit = 50_000
    f.deductions.ppf_contribution = 100_000
    f.deductions.elss_investment = 50_000
    f.deductions.self_premium = 20_000
    f.house_property.properties.append(
        HousePropertyEntry(property_type="let_out", annual_rent=300_000,
                           municipal_tax=10_000, loan_interest=150_000)
    )
    f.determine_itr_form()
    return f


def confirm(filing: TaxFiling, *sections: str) -> TaxFiling:
    """Mark income/deduction sections confirmed (empty judgements — gate, not validation)."""
    for s in sections:
        filing.section_confirmations[s] = SectionConfirmation(
            section=s, confirmed_at="now", judgements=[], summary="ok"
        )
    return filing


def confirm_personal(filing: TaxFiling) -> TaxFiling:
    """Mark personal-info sections (identity/address/bank) confirmed."""
    filing.personal_info.confirmed_sections = ["identity", "address", "bank"]
    return filing


def complete_personal(filing: TaxFiling) -> TaxFiling:
    """Populate valid personal-info VALUES so the CBDT validator (PAN/Aadhaar/
    bank/address) passes — required for ITR generation."""
    pi = filing.personal_info
    pi.name = "Asha Verma"
    pi.pan = "ABCDE1234F"
    pi.aadhaar = "123456789012"
    pi.dob = "1990-01-01"
    pi.address = "12 MG Road, Indiranagar"
    pi.city = "Bengaluru"
    pi.state = "Karnataka"
    pi.pin_code = "560038"
    pi.bank_name = "HDFC Bank"
    pi.bank_account = "50100123456789"
    pi.bank_ifsc = "HDFC0001234"
    return filing


def fully_confirm(filing: TaxFiling) -> TaxFiling:
    """Confirm everything required to file: all non-zero income + personal info."""
    confirm(filing, *filing.get_non_zero_sections())
    confirm_personal(filing)
    return filing


def doc(doc_type: str, **extraction) -> dict:
    """A simulated parsed-document record (as list_tax_documents returns)."""
    return {"doc_type": doc_type, "extraction_json": dict(extraction)}
