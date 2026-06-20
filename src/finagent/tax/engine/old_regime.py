"""Old regime tax computation — AY 2026-27.

Full Chapter VI-A deductions, Section 10 exemptions, 30% rental deduction.
Standard deduction: ₹50,000.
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
    """Compute tax liability under old regime.

    Args:
        filing: Complete TaxFiling with income and deduction data.
        slabs: Old regime slab config (old_regime_ay2026_27.json).

    Returns:
        TaxComputation with all intermediate and final values.
    """
    salary = filing.salary
    cg = filing.capital_gains
    other = filing.other_income
    deductions = filing.deductions

    # --- Gross Salary ---
    gross_salary = salary.gross_salary + salary.perquisites + salary.profits_in_lieu

    # --- Section 10 Exemptions ---
    exemptions = salary.hra_exemption + salary.lta_exemption + salary.other_exemptions

    # --- Section 16: Standard deduction + professional tax + entertainment ---
    standard_deduction = (
        salary.standard_deduction
        if salary.standard_deduction > 0
        else slabs["standard_deduction"]
    )
    section_16 = standard_deduction + salary.professional_tax + salary.entertainment_allowance

    net_salary = max(0, gross_salary - exemptions - section_16)

    # --- Other Income ---
    # Rental: 30% standard deduction on net rental income (after municipal tax)
    net_rental = other.rental_income - other.rental_municipal_tax
    rental_std_deduction = 0.30 * max(0, net_rental)
    taxable_rental = max(0, net_rental - rental_std_deduction)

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

    # --- Chapter VI-A Deductions ---
    # 80C (capped at ₹1.5L)
    sec_80c = deductions.sec_80c_total

    # 80CCD(1B) — NPS self (capped at ₹50K)
    sec_80ccd_1b = min(deductions.nps_additional, 50000)

    # 80CCD(2) — Employer NPS (10% private, 14% govt)
    # Use 10% as conservative cap since we can't distinguish govt/private
    ccd2_pct = slabs.get("deduction_limits", {}).get("80CCD_2", {}).get(
        "max_pct_of_basic_private", 0.10
    )
    ccd2_cap = salary.gross_salary * ccd2_pct
    sec_80ccd_2 = min(deductions.employer_nps_80ccd2, ccd2_cap) if ccd2_cap > 0 else deductions.employer_nps_80ccd2

    # 80D — Medical insurance
    sec_80d = deductions.self_premium + deductions.parents_premium + deductions.preventive_health

    # 80E — Education loan interest (no limit)
    sec_80e = deductions.education_loan_interest

    # 80G — Donations
    sec_80g = deductions.donations_100_pct + (deductions.donations_50_pct * 0.50)

    # 80TTA/80TTB — Savings interest deduction
    sec_80tta = deductions.savings_interest_deduction

    # Section 24(b) — Home loan interest (capped at ₹2L)
    sec_24b = min(deductions.home_loan_interest, 200000)

    total_deductions = (
        sec_80c + sec_80ccd_1b + sec_80ccd_2 + sec_80d
        + sec_80e + sec_80g + sec_80tta + sec_24b
    )

    # Build breakdown for agent explanations
    deduction_breakdown = {}
    if sec_80c > 0:
        deduction_breakdown["80C"] = sec_80c
    if sec_80ccd_1b > 0:
        deduction_breakdown["80CCD(1B)"] = sec_80ccd_1b
    if sec_80ccd_2 > 0:
        deduction_breakdown["80CCD(2)"] = sec_80ccd_2
    if sec_80d > 0:
        deduction_breakdown["80D"] = sec_80d
    if sec_80e > 0:
        deduction_breakdown["80E"] = sec_80e
    if sec_80g > 0:
        deduction_breakdown["80G"] = sec_80g
    if sec_80tta > 0:
        deduction_breakdown["80TTA"] = sec_80tta
    if sec_24b > 0:
        deduction_breakdown["24(b)"] = sec_24b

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
        regime=TaxRegime.OLD,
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
