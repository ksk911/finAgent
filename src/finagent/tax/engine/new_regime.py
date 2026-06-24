"""New regime tax computation — AY 2026-27.

Limited deductions: only standard deduction (₹75K) and 80CCD(2) employer NPS.
No HRA, LTA, 80C, 80D, 80E, home loan interest (self-occupied), etc.
30% standard deduction on let-out rental income IS allowed (Sec 24(a)).
Surcharge capped at 25%.

Covers ALL income heads and special-rate incomes:
- Salary (Sec 17) — only standard deduction
- House Property (Sec 22-27, 30% std deduction on let-out, loss cap Sec 71(3A))
- Capital Gains: Equity STCG (111A), Equity LTCG (112A), Property/Gold LTCG (112),
  Debt (slab rate), F&O (business income), RSU/ESOP
- Other Sources: Interest, Dividends, Freelance (44ADA), Winnings (115BB), Crypto (115BBH)
- Deductions: ONLY 80CCD(2) employer NPS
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
    interest = filing.interest_income
    dividends = filing.dividend_income
    winnings = filing.winnings_income
    crypto = filing.crypto_income
    freelance = filing.freelance_income
    hp = filing.house_property
    deductions = filing.deductions

    # =========================================================================
    # 1. SALARY INCOME
    # =========================================================================
    gross_salary = salary.gross_salary + salary.perquisites + salary.profits_in_lieu

    # New regime: ONLY standard deduction (no HRA, LTA, professional tax deduction)
    standard_deduction = (
        salary.standard_deduction
        if salary.standard_deduction > 0
        else slabs["standard_deduction"]
    )
    net_salary = max(0, gross_salary - standard_deduction)

    # =========================================================================
    # 2. HOUSE PROPERTY INCOME
    # =========================================================================
    # New regime: NO 30% standard deduction on rental income
    # But the HousePropertyEntry.net_income already applies 30% for let-out.
    # We need to recompute without 30% for new regime.
    raw_hp_income = _compute_hp_income_new_regime(hp)

    # Section 71(3A): Loss from HP can only be set off up to ₹2L against other heads
    hp_loss_setoff_limit = slabs.get("house_property", {}).get("loss_setoff_limit", 200000)
    if raw_hp_income < 0:
        hp_income_for_gti = max(-hp_loss_setoff_limit, raw_hp_income)
    else:
        hp_income_for_gti = raw_hp_income

    # =========================================================================
    # 3. OTHER INCOME (Schedule OS — slab rate)
    # =========================================================================
    other_income_slab = (
        interest.total
        + dividends.total
        + other.other_sources
    )

    # Freelance / Business income under 44ADA (presumptive) — taxed at slab rate
    freelance_taxable = freelance.taxable_profit

    # F&O / Derivatives — non-speculative business income, taxed at slab rate
    fno_income = cg.fno_profit  # Can be negative (loss)

    # =========================================================================
    # 4. CAPITAL GAINS — SLAB RATE PORTION
    # =========================================================================
    # Debt MF gains — taxed at slab rate
    debt_gains = cg.debt_stcg + cg.debt_ltcg

    # Property STCG (held < 2 years) — taxed at slab rate
    property_stcg = cg.property_stcg

    # Gold STCG (held < 2 years) — taxed at slab rate
    gold_stcg = _compute_gold_stcg(cg)

    # =========================================================================
    # 5. GROSS TOTAL INCOME
    # =========================================================================
    gross_total_income = (
        net_salary
        + hp_income_for_gti
        + other_income_slab
        + freelance_taxable
        + max(0, fno_income)  # F&O loss cannot reduce GTI of other heads
        + debt_gains
        + property_stcg
        + gold_stcg
    )
    # F&O loss set-off against freelance (same head — business income)
    if fno_income < 0 and freelance_taxable > 0:
        fno_setoff = min(freelance_taxable, abs(fno_income))
        gross_total_income -= fno_setoff

    # =========================================================================
    # 6. DEDUCTIONS (New Regime — only 80CCD(2))
    # =========================================================================
    # 80CCD(2) — Employer NPS: 14% of Basic+DA for ALL employees in new regime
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

    # =========================================================================
    # 7. TAXABLE INCOME
    # =========================================================================
    taxable_income = max(0, gross_total_income - total_deductions)

    # =========================================================================
    # 8. TAX ON NORMAL INCOME (Slab Rates)
    # =========================================================================
    tax_on_normal_income = compute_slab_tax(taxable_income, slabs["slabs"])

    # =========================================================================
    # 9. CAPITAL GAINS AT SPECIAL RATES
    # =========================================================================
    # --- Equity STCG (Section 111A) @ 20% ---
    # Combine equity + MF STCG
    total_equity_stcg = cg.equity_stcg + cg.mf_stcg

    # --- RSU capital gains ---
    rsu_gain = max(0, cg.rsu_sale - cg.rsu_cost)
    if cg.rsu_is_ltcg:
        rsu_ltcg = rsu_gain
        rsu_stcg = 0.0
    else:
        rsu_stcg = rsu_gain
        rsu_ltcg = 0.0

    total_equity_stcg += rsu_stcg

    # --- Equity LTCG (Section 112A) @ 12.5% above ₹1.25L ---
    total_equity_ltcg = cg.equity_ltcg + cg.mf_ltcg + rsu_ltcg
    equity_ltcg_taxable = compute_ltcg_taxable(total_equity_ltcg, slabs["capital_gains"])

    # --- Property LTCG (Section 112) @ 12.5% ---
    property_ltcg = cg.property_ltcg
    property_ltcg_rate = slabs["capital_gains"].get("property_ltcg", {}).get("rate", 0.125)

    # --- Gold LTCG (Section 112) @ 12.5% ---
    gold_ltcg = _compute_gold_ltcg(cg)
    gold_ltcg_rate = slabs["capital_gains"].get("gold_ltcg", {}).get("rate", 0.125)

    # Compute equity CG tax
    cg_tax_stcg, cg_tax_ltcg = compute_capital_gains_tax(
        total_equity_stcg, equity_ltcg_taxable, slabs["capital_gains"]
    )

    # Property LTCG tax
    property_ltcg_tax = property_ltcg * property_ltcg_rate

    # Gold LTCG tax
    gold_ltcg_tax = gold_ltcg * gold_ltcg_rate

    special_rate_cg_tax = cg_tax_stcg + cg_tax_ltcg + property_ltcg_tax + gold_ltcg_tax

    # =========================================================================
    # 10. SPECIAL RATE INCOME (Flat 30%)
    # =========================================================================
    # Crypto / VDA (Section 115BBH)
    crypto_taxable = crypto.taxable_gain
    crypto_rate = slabs.get("special_rates", {}).get("crypto_vda", {}).get("rate", 0.30)
    crypto_tax = crypto_taxable * crypto_rate

    # Winnings (Section 115BB)
    winnings_total = winnings.total
    winnings_rate = slabs.get("special_rates", {}).get("winnings", {}).get("rate", 0.30)
    winnings_tax = winnings_total * winnings_rate

    total_special_income_tax = crypto_tax + winnings_tax

    # =========================================================================
    # 11. SURCHARGE
    # =========================================================================
    total_income_for_surcharge = (
        taxable_income
        + total_equity_stcg + equity_ltcg_taxable
        + property_ltcg + gold_ltcg
        + crypto_taxable + winnings_total
    )

    surcharge_on_normal = compute_surcharge(
        tax_on_normal_income, total_income_for_surcharge, slabs["surcharge"]
    )
    surcharge_on_cg = (
        compute_surcharge(special_rate_cg_tax, total_income_for_surcharge, slabs["surcharge"])
        if special_rate_cg_tax > 0
        else 0.0
    )
    surcharge_on_special = (
        compute_surcharge(total_special_income_tax, total_income_for_surcharge, slabs["surcharge"])
        if total_special_income_tax > 0
        else 0.0
    )
    surcharge = surcharge_on_normal + surcharge_on_cg + surcharge_on_special

    # =========================================================================
    # 12. CESS (4% Health & Education)
    # =========================================================================
    cess_rate = slabs["cess"]["rate"]
    cess_on_normal = compute_cess(tax_on_normal_income + surcharge_on_normal, cess_rate)
    cess_on_cg = compute_cess(special_rate_cg_tax + surcharge_on_cg, cess_rate)
    cess_on_special = compute_cess(total_special_income_tax + surcharge_on_special, cess_rate)
    cess = cess_on_normal + cess_on_cg + cess_on_special

    # =========================================================================
    # 13. REBATE 87A (only on normal income — not CG, not crypto/winnings)
    # =========================================================================
    normal_tax_before_rebate = tax_on_normal_income + surcharge_on_normal + cess_on_normal
    rebate = compute_rebate_87a(normal_tax_before_rebate, taxable_income, slabs["rebate_87a"])

    # =========================================================================
    # 14. TOTAL TAX LIABILITY
    # =========================================================================
    normal_tax_after_rebate = max(0, normal_tax_before_rebate - rebate)
    cg_tax_total = special_rate_cg_tax + surcharge_on_cg + cess_on_cg
    special_income_tax_total = total_special_income_tax + surcharge_on_special + cess_on_special
    total_tax_liability = normal_tax_after_rebate + cg_tax_total + special_income_tax_total

    # =========================================================================
    # 15. TDS / ADVANCE TAX / REFUND
    # =========================================================================
    tds_salary = salary.tds_deducted
    tds_non_salary = filing.tds_non_salary
    tcs = filing.tcs
    advance_tax_paid = filing.advance_tax_paid
    self_assessment_tax_paid = filing.self_assessment_tax_paid
    total_prepaid = tds_salary + tds_non_salary + tcs + advance_tax_paid + self_assessment_tax_paid
    tax_refund_or_payable = total_tax_liability - total_prepaid

    # =========================================================================
    # 16. EFFECTIVE TAX RATE
    # =========================================================================
    total_earned = (
        gross_total_income
        + total_equity_stcg + equity_ltcg_taxable
        + property_ltcg + gold_ltcg
        + crypto_taxable + winnings_total
    )
    effective_tax_rate = (total_tax_liability / total_earned) if total_earned > 0 else 0

    # =========================================================================
    # 17. AGGREGATE TAX ON INCOME
    # =========================================================================
    tax_on_income = tax_on_normal_income + special_rate_cg_tax + total_special_income_tax

    return TaxComputation(
        regime=TaxRegime.NEW,
        gross_total_income=gross_total_income,
        total_deductions=total_deductions,
        taxable_income=taxable_income,
        tax_on_income=tax_on_income,
        surcharge=surcharge,
        cess=cess,
        total_tax_liability=total_tax_liability,
        tds_already_paid=tds_salary + tds_non_salary + tcs,
        advance_tax_paid=advance_tax_paid,
        self_assessment_tax=self_assessment_tax_paid,
        tax_refund_or_payable=tax_refund_or_payable,
        effective_tax_rate=effective_tax_rate,
        rebate_87a=rebate,
        deduction_breakdown=deduction_breakdown,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _compute_hp_income_new_regime(hp) -> float:
    """Compute house property income under new regime.

    Under new regime, let-out properties get:
    - NAV = Rent - Municipal Tax (same as old regime)
    - 30% standard deduction on NAV (allowed under both regimes per Sec 24(a))
    - Loan interest deduction still allowed (no cap for let-out)

    Self-occupied: same as old regime (annual value = 0, interest capped at ₹2L)
    """
    if not hp.properties:
        return 0.0

    total = 0.0
    for p in hp.properties:
        if p.property_type == "self_occupied":
            # Annual value = 0, only loss from interest (capped at ₹2L)
            total += -min(p.loan_interest + (p.pre_construction_interest / 5), 200000)
        else:
            # Let-out: NAV = Rent - Municipal Tax, then 30% std deduction
            nav = max(0, p.annual_rent - p.municipal_tax)
            std_deduction = nav * 0.30
            total_interest = p.loan_interest + (p.pre_construction_interest / 5)
            total += nav - std_deduction - total_interest

    return total


def _compute_gold_stcg(cg) -> float:
    """Compute gold STCG (held < 2 years → slab rate)."""
    if cg.gold_sale <= 0:
        return 0.0

    gain = max(0, cg.gold_sale - cg.gold_cost)

    if cg.gold_year:
        try:
            purchase_year = int(cg.gold_year.split("-")[0]) if "-" in cg.gold_year else int(cg.gold_year)
            if purchase_year >= 2024:
                return gain
            else:
                return 0.0
        except (ValueError, IndexError):
            pass

    return 0.0


def _compute_gold_ltcg(cg) -> float:
    """Compute gold LTCG (held > 2 years → 12.5% flat rate, no indexation)."""
    if cg.gold_sale <= 0:
        return 0.0

    gain = max(0, cg.gold_sale - cg.gold_cost)

    if cg.gold_year:
        try:
            purchase_year = int(cg.gold_year.split("-")[0]) if "-" in cg.gold_year else int(cg.gold_year)
            if purchase_year < 2024:
                return gain
            else:
                return 0.0
        except (ValueError, IndexError):
            pass

    # Default to LTCG if no year info
    return gain
