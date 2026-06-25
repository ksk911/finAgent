"""Smoke tests for the tax/ folder scaffold.

Proves every layer is importable AND callable (no NotImplementedError) and that
the compute gate enforces the confirmed-data invariant. These are deliberately
thin — depth lands per the plan's phases — but they pin the interfaces so the
later migration is provably non-breaking.
"""

import pytest

from finagent.models.tax import TaxFiling, SectionConfirmation
from finagent.tax import schema as tax_schema
from finagent.tax import io as tax_io
from finagent.tax import reconcile as tax_reconcile
from finagent.tax import validate as tax_validate
from finagent.tax import compute_engine
from finagent.tax.compute_engine import gate


def _salary_filing() -> TaxFiling:
    f = TaxFiling(user_id=1)
    f.salary.gross_salary = 1_200_000
    f.determine_itr_form()
    return f


# --- compute_engine + gate --------------------------------------------------

def test_compute_engine_reexports_callable():
    assert callable(compute_engine.compute_tax)
    assert callable(compute_engine.load_slabs)


def test_output_layer_reexports_builders():
    from finagent.tax import output
    assert callable(output.build_itr1_json)
    assert callable(output.build_itr2_json)


def test_gate_preview_passes_unconfirmed():
    f = _salary_filing()
    assert gate.gated(f, "preview") is f  # provisional, no gate


def test_gate_final_raises_on_unconfirmed():
    f = _salary_filing()
    assert "salary" in f.get_unconfirmed_sections()
    with pytest.raises(gate.UnconfirmedDataError):
        gate.gated(f, "final")


def test_gate_final_passes_when_confirmed():
    from tests.tax._simul import fully_confirm
    f = fully_confirm(_salary_filing())  # income + personal info
    assert gate.gated(f, "final") is f


def test_gate_rejects_bad_mode():
    with pytest.raises(ValueError):
        gate.gated(_salary_filing(), "nonsense")


# --- io / reconcile / validate ----------------------------------------------

def test_assemble_merges_form16():
    f = tax_io.assemble(
        user_id=1,
        parsed_documents=[{"doc_type": "form16",
                           "extraction_json": {"gross_salary": 900000, "tds_deducted": 40000}}],
    )
    assert f.salary.gross_salary == 900000
    assert f.itr_form is not None


def test_reconcile_returns_issue_list():
    f = _salary_filing()
    f.deductions.ppf_contribution = 200000  # over 80C cap
    issues = tax_reconcile.reconcile(f)
    assert any(i.type == "deduction_over_limit" for i in issues)


def test_validate_returns_validation_result():
    result = tax_validate.validate_filing(_salary_filing())
    assert isinstance(result, tax_validate.ValidationResult)
    # Structured issues + string bridge both available.
    assert all(isinstance(i, tax_validate.ValidationIssue) for i in result.errors)
    errors, warnings = result.messages()
    assert isinstance(errors, list) and isinstance(warnings, list)


def test_validate_flags_incomplete_filing():
    # The CBDT validator (tax/validate) flags a bare filing
    # (missing PAN/bank/income). Detailed validator behavior: tests/tax/test_validator.py.
    result = tax_validate.validate_filing(TaxFiling(user_id=1))
    assert not result.is_valid  # a bare filing is not fileable
    assert result.errors  # structured issues present


# --- schema (the one tool) --------------------------------------------------

def test_schema_describes_all_sections():
    out = tax_schema.describe_schema(_salary_filing())
    section_ids = {s["section"] for s in out["sections"]}
    assert {"salary", "interest", "capgains", "deductions", "tds"} <= section_ids
    assert "source" in out["layers"] and out["layers"]["source"]["access"] == "read-only"


def test_schema_includes_how_to_edit_and_values():
    out = tax_schema.describe_schema(_salary_filing())
    by_id = {s["section"]: s for s in out["sections"]}
    # editable section points at the existing edit tool
    assert by_id["interest"]["how_to_edit"]["tool"] == "tax_update_filing"
    # current value surfaced
    sal_fields = {fld["name"]: fld["value"] for fld in by_id["salary"]["fields"]}
    assert sal_fields["gross_salary"] == 1_200_000
