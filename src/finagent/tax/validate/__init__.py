"""Validate layer — pre-export checks.

Runs structural/consistency checks before ITR generation: errors block export,
warnings inform. ``tax_generate_itr`` references
``finagent.tax.engine.validator.validate_filing`` (which doesn't exist yet);
this is its home. Wiring that reference here is plan Phase P2.

WORKING: ``validate_filing`` is implemented and callable. Conservative by
design — it only errors on clearly unfileable states, so wiring it in later
cannot tighten behavior unexpectedly.
"""

from __future__ import annotations

from finagent.models.tax import TaxFiling


def validate_filing(filing: TaxFiling) -> tuple[list[str], list[str]]:
    """Return ``(errors, warnings)``. Errors block ITR export; warnings inform.

    v0 checks (extended in later phases):
    - error: nothing to file (no income across any head)
    - error: ITR form not determined
    - warning: non-zero sections not yet confirmed by Arth
    - warning: regimes not computed (run tax_compute first)
    """
    errors: list[str] = []
    warnings: list[str] = []

    has_income = any([
        filing.salary.gross_salary > 0,
        filing.interest_income.total > 0,
        filing.dividend_income.total > 0,
        filing.winnings_income.total > 0,
        filing.house_property.properties,
        filing.freelance_income.gross_receipts > 0,
        filing.crypto_income.sale_value > 0,
        any([
            filing.capital_gains.equity_stcg, filing.capital_gains.equity_ltcg,
            filing.capital_gains.mf_stcg, filing.capital_gains.mf_ltcg,
            filing.capital_gains.debt_stcg, filing.capital_gains.debt_ltcg,
            filing.capital_gains.fno_profit, filing.capital_gains.rsu_sale,
            filing.capital_gains.property_sale, filing.capital_gains.gold_sale,
        ]),
    ])
    if not has_income:
        errors.append("No income found in any head — nothing to file.")

    if filing.itr_form is None:
        errors.append("ITR form not determined — run computation first.")

    unconfirmed = filing.get_unconfirmed_sections()
    if unconfirmed:
        warnings.append(
            "Unconfirmed section(s): " + ", ".join(unconfirmed)
            + ". Confirm each before filing."
        )

    if filing.old_regime is None and filing.new_regime is None:
        warnings.append("Regimes not computed — run tax_compute first.")

    return errors, warnings


__all__ = ["validate_filing"]
