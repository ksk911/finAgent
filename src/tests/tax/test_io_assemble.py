"""Unit tests — tax.io.assemble (raw docs + manual inputs → working filing)."""

from finagent.models.tax import TaxFiling, ITRForm
from finagent.tax import io as tax_io
from tests.tax._simul import doc


def test_form16_populates_salary():
    f = tax_io.assemble(user_id=1, parsed_documents=[
        doc("form16", gross_salary=950_000, tds_deducted=45_000, employer_name="Acme"),
    ])
    assert f.salary.gross_salary == 950_000
    assert f.salary.tds_deducted == 45_000
    assert f.salary.employer_name == "Acme"


def test_bank_and_cg_docs_populate_heads():
    f = tax_io.assemble(user_id=1, parsed_documents=[
        doc("bank_interest", savings_interest=8_000, fd_interest=42_000),
        doc("mf_capital_gains", equity_stcg=30_000, equity_ltcg=150_000),
    ])
    assert f.interest_income.fd_interest == 42_000
    assert f.capital_gains.equity_ltcg == 150_000


def test_manual_inputs_override():
    f = tax_io.assemble(user_id=1, manual_inputs={"interest_income": {"fd_interest": 5_000}})
    assert f.interest_income.fd_interest == 5_000


def test_base_filing_is_preserved_and_merged():
    base = TaxFiling(user_id=1)
    base.salary.gross_salary = 700_000
    f = tax_io.assemble(user_id=1,
                        parsed_documents=[doc("bank_interest", fd_interest=10_000)],
                        base=base)
    assert f.salary.gross_salary == 700_000   # preserved
    assert f.interest_income.fd_interest == 10_000  # merged


def test_extraction_json_as_list_is_handled():
    rec = {"doc_type": "form16", "extraction_json": [{"gross_salary": 500_000}]}
    f = tax_io.assemble(user_id=1, parsed_documents=[rec])
    assert f.salary.gross_salary == 500_000


def test_malformed_docs_are_skipped_defensively():
    f = tax_io.assemble(user_id=1, parsed_documents=[
        {"doc_type": "form16", "extraction_json": None},
        {"doc_type": "unknown", "extraction_json": {"x": 1}},
        {"extraction_json": {"gross_salary": 1}},  # no doc_type
    ])
    assert f.salary.gross_salary == 0  # nothing applied, no crash


def test_itr_form_determined_after_assemble():
    f = tax_io.assemble(user_id=1, parsed_documents=[doc("form16", gross_salary=400_000)])
    assert f.itr_form in (ITRForm.ITR1, ITRForm.ITR2)


def test_empty_inputs_yield_empty_filing():
    f = tax_io.assemble(user_id=7)
    assert f.user_id == 7
    assert f.salary.gross_salary == 0


# --- apply_form16: canonical Form 16 merge (duck-typed connector results) ---

class _FakeForm16Result:
    """Minimal Form16Result stand-in — duck-typed, no connector import."""
    def __init__(self, gross, confidence, employer_tan="AAAA0000A"):
        from finagent.models.tax import SalaryIncome, Deductions
        self.salary = SalaryIncome(gross_salary=gross, employer_tan=employer_tan)
        self.deductions = Deductions(ppf_contribution=50_000)
        self.confidence = confidence


def test_apply_form16_sets_salary_and_deductions():
    f = TaxFiling(user_id=1)
    tax_io.apply_form16(f, [_FakeForm16Result(800_000, 0.9)])
    assert f.salary.gross_salary == 800_000
    assert f.deductions.ppf_contribution == 50_000


def test_apply_form16_picks_highest_confidence():
    f = TaxFiling(user_id=1)
    tax_io.apply_form16(f, [
        _FakeForm16Result(500_000, 0.4),
        _FakeForm16Result(950_000, 0.95),  # winner
        _FakeForm16Result(700_000, 0.7),
    ])
    assert f.salary.gross_salary == 950_000


def test_apply_form16_empty_is_noop():
    f = TaxFiling(user_id=1)
    f.salary.gross_salary = 123
    tax_io.apply_form16(f, [])
    assert f.salary.gross_salary == 123


def test_apply_form16_ignores_non_form16_objects():
    f = TaxFiling(user_id=1)
    tax_io.apply_form16(f, [object(), "not a result"])
    assert f.salary.gross_salary == 0
