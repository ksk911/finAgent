"""Unit tests — tax.validate.validate_filing (pre-export checks)."""

from finagent.models.tax import TaxFiling
from finagent.tax import validate as V
from tests.tax._simul import salary_only, all_heads, confirm


def test_empty_filing_errors_nothing_to_file():
    errors, _ = V.validate_filing(TaxFiling(user_id=1))
    assert any("nothing to file" in e.lower() for e in errors)


def test_no_itr_form_is_error():
    f = TaxFiling(user_id=1)
    f.salary.gross_salary = 500_000  # has income but never ran determine_itr_form
    errors, _ = V.validate_filing(f)
    assert any("itr form" in e.lower() for e in errors)


def test_salary_filing_is_fileable():
    errors, _ = V.validate_filing(salary_only())
    assert errors == []


def test_unconfirmed_sections_warn_not_error():
    errors, warnings = V.validate_filing(all_heads())
    assert errors == []
    assert any("unconfirmed" in w.lower() for w in warnings)


def test_regimes_not_computed_warns():
    _, warnings = V.validate_filing(salary_only())
    assert any("regime" in w.lower() for w in warnings)


def test_returns_two_lists():
    out = V.validate_filing(confirm(salary_only(), "salary"))
    assert isinstance(out, tuple) and len(out) == 2
    assert all(isinstance(x, list) for x in out)


def test_engine_validator_shim_resolves_to_real_impl():
    """tax_generate_itr imports from finagent.tax.engine.validator — must work."""
    from finagent.tax.engine.validator import validate_filing as shimmed
    assert shimmed is V.validate_filing
