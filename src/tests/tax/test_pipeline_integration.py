"""Integration test — the tax/ layers working together with simulated data.

Exercises the intended flow end to end (no DB, no API, no LLM):
  io.assemble → reconcile → optimize.compare_regimes (preview)
  → confirm sections → compute_engine gate (final) → validate
"""

from finagent.tax import io as tax_io
from finagent.tax import reconcile as tax_reconcile
from finagent.tax import validate as tax_validate
from finagent.tax import schema as tax_schema
from finagent.tax.optimize import compare_regimes
from finagent.tax.compute_engine import gate
from finagent.tax.compute_engine.gate import UnconfirmedDataError
from tests.tax._simul import doc, confirm, fully_confirm, complete_personal

import pytest


def test_full_tax_folder_pipeline():
    # 1. assemble from simulated uploaded docs
    filing = tax_io.assemble(user_id=1, parsed_documents=[
        doc("form16", gross_salary=1_800_000, tds_deducted=250_000, employer_name="Acme"),
        doc("bank_interest", savings_interest=12_000, fd_interest=60_000),
        doc("mf_capital_gains", equity_stcg=80_000, equity_ltcg=200_000),
    ])
    filing.tds_salary = 250_000

    # 2. reconcile — advisory, never mutates
    issues = tax_reconcile.reconcile(filing)
    assert isinstance(issues, list)

    # 3. schema reflects assembled values + flags unconfirmed
    sch = tax_schema.describe_schema(filing)
    by_id = {s["section"]: s for s in sch["sections"]}
    assert by_id["salary"]["confirmed"] is False
    assert "gross_salary" in by_id["salary"]["non_zero_fields"]

    # 4. preview compute works on unconfirmed data
    compare_regimes(filing)
    assert filing.new_regime is not None

    # 5. final compute is BLOCKED until everything required to file is confirmed
    with pytest.raises(UnconfirmedDataError):
        gate.gated(filing, "final")

    # income confirmed but personal info still missing → still blocked
    confirm(filing, *filing.get_non_zero_sections())
    with pytest.raises(UnconfirmedDataError):
        gate.gated(filing, "final")

    fully_confirm(filing)  # + personal info confirmed
    assert gate.gated(filing, "final") is filing  # now allowed

    # 6. validate — fileable once personal-info values are present (CBDT validator)
    complete_personal(filing)
    errors, _ = tax_validate.validate_filing(filing).messages()
    assert errors == []


def test_editing_after_confirm_reblocks_final():
    filing = tax_io.assemble(user_id=1, parsed_documents=[
        doc("form16", gross_salary=900_000),
    ])
    fully_confirm(filing)
    assert gate.gated(filing, "final") is filing

    # simulate an edit revoking the section's confirmation (working-layer write)
    filing.unconfirm_section("salary")
    with pytest.raises(UnconfirmedDataError):
        gate.gated(filing, "final")
