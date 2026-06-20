"""New regime tax computation — AY 2026-27.

Limited deductions: only standard deduction (₹75K) and 80CCD(2) employer NPS.
No HRA, LTA, 80C, 80D, 80E, home loan interest, etc.
No 30% standard deduction on rental income.
Surcharge capped at 25%.
"""

from __future__ import annotations

from finagent.models.tax import TaxComputation, TaxFiling, TaxRegime
from finagent.tax.engine.common import (
    compute_capital_gains_tax,
    compute_cess,
    compute_ltcg_taxable,
    compute_rebate_87a,
    compute_slab_tax,
    compute_surcharge,
)


def compute(filing: TaxFiling, slabs: dict) -> TaxComputation:
    """Compute tax liability under new regime.

    Args:
        filing: Complete TaxFiling with income and deduction data.
        slabs: New regime slab config (new_regime_ay2026_27.json).

    Returns:
        TaxComputation with all intermediate and final values.
    """
    salary = filing.salary
    cg = filing.capital_gains
    other = filing.other_income
    deductions = filing.deductions

    # --- Gross Salary ---
    gross_salary = salary.gross_salary + salary.perquisites + salary.profits_in_lieu

    # --- Standard deduction only (no exemptions, no professional tax deduction) ---
    standard_deduction = (
        salary.standard_deduction
        if salary.standard_deduction > 0
        else slabs["standard_deduction"]
    )
    net_salary = max(0, gross_salary - standard_deduction)

    # --- Other Income ---
    # No 30% standard deduction on rental income in new regime
    net_rental = other.rental_income - other.rental_municipal_tax
    taxable_rental = max(0, net_rental)

    other_income = (
        other.savings_interest
        + other.fd_interest
        + other.rd_interest
        + other.dividend_income
        + taxable_rental
        + other.other_sources
    )

    # --- Capital Gains (slab-rate portion) ---
    debt_gains = cg.debt_stcg + cg.debt_ltcg
    property_gains = cg.property_stcg + cg.property_ltcg

    # --- Gross Total Income ---
    gross_total_income = net_salary + other_income + debt_gains + property_gains

    # --- Deductions: only 80CCD(2) allowed ---
    # 14% of Basic+DA for all employees under new regime
    ccd2_pct = slabs.get("deduction_limits", {}).get("80CCD_2", {}).get(
        "max_pct_of_basic", 0.14
    )
    ccd2_cap = salary.gross_salary * ccd2_pct
    sec_80ccd_2 = min(deductions.employer_nps_80ccd2, ccd2_cap) if ccd2_cap > 0 else deductions.employer_nps_80ccd2

    total_deductions = sec_80ccd_2

    # Build breakdown for agent explanations
    deduction_breakdown = {}
    if sec_80ccd_2 > 0:
        deduction_breakdown["80CCD(2)"] = sec_80ccd_2

    # --- Taxable Income ---
    taxable_income = max(0, gross_total_income - total_deductions)

    # --- Slab Tax ---
    tax_on_normal_income = compute_slab_tax(taxable_income, slabs["slabs"])

    # --- Capital Gains at special rates ---
    equity_stcg = cg.equity_stcg
    equity_ltcg_taxable = compute_ltcg_taxable(cg.equity_ltcg, slabs["capital_gains"])
    cg_tax_stcg, cg_tax_ltcg = compute_capital_gains_tax(
        equity_stcg, equity_ltcg_taxable, slabs["capital_gains"]
    )
    special_rate_cg_tax = cg_tax_stcg + cg_tax_ltcg

    # --- Surcharge (computed separately for normal and CG) ---
    total_income_for_surcharge = taxable_income + equity_stcg + equity_ltcg_taxable

    surcharge_on_normal = compute_surcharge(
        tax_on_normal_income, total_income_for_surcharge, slabs["surcharge"]
    )
    surcharge_on_cg = (
        compute_surcharge(special_rate_cg_tax, total_income_for_surcharge, slabs["surcharge"])
        if special_rate_cg_tax > 0
        else 0.0
    )
    surcharge = surcharge_on_normal + surcharge_on_cg

    # --- Cess ---
    cess_rate = slabs["cess"]["rate"]
    cess_on_normal = compute_cess(tax_on_normal_income + surcharge_on_normal, cess_rate)
    cess_on_cg = compute_cess(special_rate_cg_tax + surcharge_on_cg, cess_rate)
    cess = cess_on_normal + cess_on_cg

    # --- Rebate 87A (only on normal income, not CG) ---
    normal_tax_before_rebate = tax_on_normal_income + surcharge_on_normal + cess_on_normal
    rebate = compute_rebate_87a(normal_tax_before_rebate, taxable_income, slabs["rebate_87a"])

    # --- Net Tax ---
    normal_tax_after_rebate = max(0, normal_tax_before_rebate - rebate)
    cg_tax_total = special_rate_cg_tax + surcharge_on_cg + cess_on_cg
    total_tax_liability = normal_tax_after_rebate + cg_tax_total

    # --- TDS / Refund ---
    tax_on_income = tax_on_normal_income + special_rate_cg_tax
    tds_paid = salary.tds_deducted
    advance_tax_paid = filing.advance_tax_paid
    self_assessment_tax_paid = filing.self_assessment_tax_paid
    total_prepaid = tds_paid + advance_tax_paid + self_assessment_tax_paid
    tax_refund_or_payable = total_tax_liability - total_prepaid

    # Effective rate
    total_earned = gross_total_income + equity_stcg + equity_ltcg_taxable
    effective_tax_rate = (total_tax_liability / total_earned) if total_earned > 0 else 0

    return TaxComputation(
        regime=TaxRegime.NEW,
        gross_total_income=gross_total_income,
        total_deductions=total_deductions,
        taxable_income=taxable_income,
        tax_on_income=tax_on_income,
        surcharge=surcharge,
        cess=cess,
        total_tax_liability=total_tax_liability,
        tds_already_paid=tds_paid,
        advance_tax_paid=advance_tax_paid,
        self_assessment_tax=self_assessment_tax_paid,
        tax_refund_or_payable=tax_refund_or_payable,
        effective_tax_rate=effective_tax_rate,
        rebate_87a=rebate,
        deduction_breakdown=deduction_breakdown,
    )
