"""Old regime tax computation — AY 2026-27.

Full Chapter VI-A deductions, Section 10 exemptions, 30% rental deduction.
Standard deduction: ₹50,000.

Covers ALL income heads and special-rate incomes:
- Salary (Sec 17)
- House Property (Sec 22-27, loss cap Sec 71(3A))
- Capital Gains: Equity STCG (111A), Equity LTCG (112A), Property/Gold LTCG (112),
  Debt (slab rate), F&O (business income), RSU/ESOP
- Other Sources: Interest, Dividends, Freelance (44ADA), Winnings (115BB), Crypto (115BBH)
- Deductions: 80C, 80CCD(1B), 80CCD(2), 80D, 80E, 80EEB, 80G, 80GG, 80TTA,
  80DD, 80U, 80DDB, 24(b)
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
    interest = filing.interest_income
    dividends = filing.dividend_income
    winnings = filing.winnings_income
    crypto = filing.crypto_income
    freelance = filing.freelance_income
    hp = filing.house_property
    deductions = filing.deductions

    # =========================================================================
    # 1. SALARY INCOME (Section 17)
    # =========================================================================
    gross_salary = salary.gross_salary + salary.perquisites + salary.profits_in_lieu

    # Section 10 Exemptions (HRA, LTA, others)
    exemptions = salary.hra_exemption + salary.lta_exemption + salary.other_exemptions

    # Section 16: Standard deduction + professional tax + entertainment allowance
    # Old regime statutory limit is ₹50K (AY 2026-27). The Form 16 parser may store
    # ₹75K if the employer used new regime for TDS — cap it to the old regime limit.
    old_regime_std_ded_limit = slabs["standard_deduction"]  # 50000
    standard_deduction = min(
        salary.standard_deduction if salary.standard_deduction > 0 else old_regime_std_ded_limit,
        old_regime_std_ded_limit,
    )
    section_16 = standard_deduction + salary.professional_tax + salary.entertainment_allowance

    net_salary = max(0, gross_salary - exemptions - section_16)

    # =========================================================================
    # 2. HOUSE PROPERTY INCOME (Section 22-27)
    # =========================================================================
    # Compute net income from all properties (with 30% std deduction for let-out)
    raw_hp_income = hp.net_income if hp.properties else 0

    # Section 71(3A): Loss from HP can only be set off up to ₹2L against other heads
    hp_loss_setoff_limit = slabs.get("house_property", {}).get("loss_setoff_limit", 200000)
    if raw_hp_income < 0:
        # Loss — cap the set-off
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
    # Debt MF gains — taxed at slab rate (no concessional rate post-2023)
    debt_gains = cg.debt_stcg + cg.debt_ltcg

    # Property STCG (held < 2 years) — taxed at slab rate
    property_stcg = cg.property_stcg

    # Gold STCG (held < 2 years) — taxed at slab rate
    # Determine gold holding period from gold_year
    gold_stcg = _compute_gold_stcg(cg)

    # =========================================================================
    # 5. GROSS TOTAL INCOME
    # =========================================================================
    gross_total_income = (
        net_salary
        + hp_income_for_gti
        + other_income_slab
        + freelance_taxable
        + max(0, fno_income)  # F&O loss cannot reduce GTI of other heads here
        + debt_gains
        + property_stcg
        + gold_stcg
    )
    # F&O loss: can be set off against other business income only
    # For simplicity (single business), if fno_income < 0 and freelance > 0, set off
    if fno_income < 0 and freelance_taxable > 0:
        fno_setoff = min(freelance_taxable, abs(fno_income))
        gross_total_income -= fno_setoff

    # =========================================================================
    # 6. CHAPTER VI-A DEDUCTIONS (Old Regime)
    # =========================================================================
    # 80C (capped at ₹1.5L)
    sec_80c = deductions.sec_80c_total

    # 80CCD(1B) — NPS self (capped at ₹50K)
    sec_80ccd_1b = min(deductions.nps_additional, 50000)

    # 80CCD(2) — Employer NPS (10% private, 14% govt)
    ccd2_pct = slabs.get("deduction_limits", {}).get("80CCD_2", {}).get(
        "max_pct_of_basic_private", 0.10
    )
    ccd2_cap = salary.gross_salary * ccd2_pct
    sec_80ccd_2 = min(deductions.employer_nps_80ccd2, ccd2_cap) if ccd2_cap > 0 else deductions.employer_nps_80ccd2

    # 80D — Medical insurance
    sec_80d = deductions.self_premium + deductions.parents_premium + deductions.preventive_health

    # 80E — Education loan interest (no limit)
    sec_80e = deductions.education_loan_interest

    # 80EEB — Electric vehicle loan interest (max ₹1.5L)
    sec_80eeb = min(deductions.ev_loan_interest, 150000)

    # 80G — Donations
    sec_80g = deductions.donations_100_pct + (deductions.donations_50_pct * 0.50)

    # 80GG — Rent paid without HRA (least of: rent paid - 10% GTI, ₹5000/month, 25% GTI)
    sec_80gg = 0.0
    if deductions.rent_80gg_monthly > 0:
        rent_paid = deductions.rent_80gg_monthly * deductions.rent_80gg_months
        ten_pct_gti = gross_total_income * 0.10
        option_a = max(0, rent_paid - ten_pct_gti)
        option_b = 5000 * deductions.rent_80gg_months
        option_c = gross_total_income * 0.25
        sec_80gg = min(option_a, option_b, option_c)

    # 80TTA/80TTB — Savings interest deduction
    sec_80tta = deductions.savings_interest_deduction

    # 80DD — Maintenance of disabled dependent (₹75K normal / ₹1.25L severe)
    sec_80dd = deductions.disability_dependent

    # 80U — Self disability (₹75K normal / ₹1.25L severe)
    sec_80u = deductions.disability_self

    # 80DDB — Medical treatment of specified diseases (₹40K / ₹1L for seniors)
    sec_80ddb = deductions.specified_disease

    # Section 24(b) — Home loan interest (capped at ₹2L for self-occupied)
    sec_24b = min(deductions.home_loan_interest, 200000)

    total_deductions = (
        sec_80c + sec_80ccd_1b + sec_80ccd_2 + sec_80d
        + sec_80e + sec_80eeb + sec_80g + sec_80gg + sec_80tta
        + sec_80dd + sec_80u + sec_80ddb + sec_24b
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
    if sec_80eeb > 0:
        deduction_breakdown["80EEB"] = sec_80eeb
    if sec_80g > 0:
        deduction_breakdown["80G"] = sec_80g
    if sec_80gg > 0:
        deduction_breakdown["80GG"] = sec_80gg
    if sec_80tta > 0:
        deduction_breakdown["80TTA"] = sec_80tta
    if sec_80dd > 0:
        deduction_breakdown["80DD"] = sec_80dd
    if sec_80u > 0:
        deduction_breakdown["80U"] = sec_80u
    if sec_80ddb > 0:
        deduction_breakdown["80DDB"] = sec_80ddb
    if sec_24b > 0:
        deduction_breakdown["24(b)"] = sec_24b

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
    # Combine equity + MF STCG (both are listed equity)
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
    # Combine equity + MF LTCG + RSU LTCG
    total_equity_ltcg = cg.equity_ltcg + cg.mf_ltcg + rsu_ltcg
    equity_ltcg_taxable = compute_ltcg_taxable(total_equity_ltcg, slabs["capital_gains"])

    # --- Property LTCG (Section 112) @ 12.5% ---
    property_ltcg = cg.property_ltcg
    property_ltcg_rate = slabs["capital_gains"].get("property_ltcg", {}).get("rate", 0.125)

    # --- Gold LTCG (Section 112) @ 12.5% ---
    gold_ltcg = _compute_gold_ltcg(cg)
    gold_ltcg_rate = slabs["capital_gains"].get("gold_ltcg", {}).get("rate", 0.125)

    # Compute equity CG tax using common helper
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
    # Crypto / VDA (Section 115BBH) — flat 30%, no deductions, no set-off
    crypto_taxable = crypto.taxable_gain
    crypto_rate = slabs.get("special_rates", {}).get("crypto_vda", {}).get("rate", 0.30)
    crypto_tax = crypto_taxable * crypto_rate

    # Winnings (Section 115BB) — flat 30%, no deductions
    winnings_total = winnings.total
    winnings_rate = slabs.get("special_rates", {}).get("winnings", {}).get("rate", 0.30)
    winnings_tax = winnings_total * winnings_rate

    total_special_income_tax = crypto_tax + winnings_tax

    # =========================================================================
    # 11. SURCHARGE
    # =========================================================================
    # Total income for surcharge threshold includes all income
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
    # 17. AGGREGATE TAX ON INCOME (for summary display)
    # =========================================================================
    tax_on_income = tax_on_normal_income + special_rate_cg_tax + total_special_income_tax

    return TaxComputation(
        regime=TaxRegime.OLD,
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


def _compute_gold_stcg(cg) -> float:
    """Compute gold STCG (held < 2 years → slab rate).

    If gold_year is provided and holding period is < 2 years, the gain is STCG.
    If gold_year is not provided but gold_sale > gold_cost and no gold_ltcg
    field is separately populated, we assume STCG for safety.
    """
    # If property fields for gold are split (gold_sale, gold_cost) but
    # no explicit gold_stcg/ltcg split exists in the model,
    # use gold_year to determine. LTCG if held > 2 years.
    if cg.gold_sale <= 0:
        return 0.0

    gain = max(0, cg.gold_sale - cg.gold_cost)

    # Heuristic: if gold_year looks like a recent year (< 2 years from FY 2025-26)
    if cg.gold_year:
        try:
            purchase_year = int(cg.gold_year.split("-")[0]) if "-" in cg.gold_year else int(cg.gold_year)
            # FY 2025-26 → purchase in 2024 or later = STCG
            if purchase_year >= 2024:
                return gain
            else:
                return 0.0  # LTCG — handled separately
        except (ValueError, IndexError):
            pass

    # If no year info, conservatively treat as LTCG (lower tax)
    return 0.0


def _compute_gold_ltcg(cg) -> float:
    """Compute gold LTCG (held > 2 years → 12.5% flat rate, no indexation)."""
    if cg.gold_sale <= 0:
        return 0.0

    gain = max(0, cg.gold_sale - cg.gold_cost)

    if cg.gold_year:
        try:
            purchase_year = int(cg.gold_year.split("-")[0]) if "-" in cg.gold_year else int(cg.gold_year)
            # FY 2025-26 → purchase before 2024 = LTCG
            if purchase_year < 2024:
                return gain
            else:
                return 0.0  # STCG — handled in slab
        except (ValueError, IndexError):
            pass

    # If no year info, default to LTCG
    return gain
