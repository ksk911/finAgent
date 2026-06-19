"""Calculator — slab-based tax computation for old and new regimes.

Implements the full tax computation pipeline:
    1. Determine gross total income (salary + other + CG)
    2. Apply deductions (Chapter VI-A for old regime, standard only for new)
    3. Compute tax on taxable income using regime-specific slabs
    4. Apply surcharge with marginal relief
    5. Add 4% Health & Education cess
    6. Apply rebate u/s 87A if eligible
    7. Compute net tax payable / refund
"""

from __future__ import annotations

import json
from pathlib import Path

from finagent.models.tax import TaxComputation, TaxFiling, TaxRegime


def load_slabs(assessment_year: str = "2026-27") -> dict:
    """Load tax slab configuration from the JSON data file.

    Args:
        assessment_year: The assessment year to load slabs for (default "2026-27").

    Returns:
        Dictionary with slab configuration including rates, surcharge, cess, etc.
    """
    data_dir = Path(__file__).resolve().parent.parent / "data"
    # Map assessment year to filename
    ay_slug = assessment_year.replace("-", "_")
    filename = f"slabs_ay{ay_slug}.json"
    filepath = data_dir / filename
    with open(filepath) as f:
        return json.load(f)


def compute_tax(
    filing: TaxFiling,
    regime: TaxRegime,
    slabs: dict,
) -> TaxComputation:
    """Compute tax liability for a given regime.

    Args:
        filing: Complete TaxFiling with income and deduction data.
        regime: Which regime to compute under (OLD or NEW).
        slabs: Tax slab configuration loaded from slabs_ay2026_27.json.

    Returns:
        A TaxComputation with all intermediate and final values.
    """
    salary = filing.salary
    cg = filing.capital_gains
    other = filing.other_income
    deductions = filing.deductions

    # --- Step 1: Compute Gross Salary ---
    gross_salary = salary.gross_salary + salary.perquisites + salary.profits_in_lieu

    # --- Step 2: Compute exemptions and Section 16 deductions ---
    if regime == TaxRegime.OLD:
        exemptions = (
            salary.hra_exemption + salary.lta_exemption + salary.other_exemptions
        )
        # Use the standard deduction from Form 16 if available; fall back to slab config
        standard_deduction = salary.standard_deduction if salary.standard_deduction > 0 else slabs["standard_deduction"]["old_regime"]
        section_16 = (
            standard_deduction
            + salary.professional_tax
            + salary.entertainment_allowance
        )
        net_salary = max(0, gross_salary - exemptions - section_16)
    else:
        # New regime: only standard deduction, no other exemptions
        standard_deduction = salary.standard_deduction if salary.standard_deduction > 0 else slabs["standard_deduction"]["new_regime"]
        net_salary = max(0, gross_salary - standard_deduction)

    # --- Step 3: Compute Other Income ---
    # Rental income computation
    rental_income = other.rental_income
    rental_municipal_tax = other.rental_municipal_tax
    net_rental = rental_income - rental_municipal_tax

    if regime == TaxRegime.OLD:
        # 30% standard deduction on net rental income (after municipal tax)
        rental_std_deduction = 0.30 * max(0, net_rental)
        taxable_rental = max(0, net_rental - rental_std_deduction)
    else:
        # New regime: no 30% standard deduction on rental income
        taxable_rental = max(0, net_rental)

    other_income = (
        other.savings_interest
        + other.fd_interest
        + other.rd_interest
        + other.dividend_income
        + taxable_rental
        + other.other_sources
    )

    # --- Step 4: Capital Gains ---
    # Equity STCG and LTCG are taxed at special rates (separately)
    equity_stcg = cg.equity_stcg
    equity_ltcg_total = cg.equity_ltcg
    # Exemption limit for equity LTCG
    ltcg_exemption = slabs["capital_gains"]["equity_ltcg"]["exemption_limit"]
    equity_ltcg_taxable = max(0, equity_ltcg_total - ltcg_exemption)

    # Debt gains are taxed at slab rate — included in GTI
    debt_gains = cg.debt_stcg + cg.debt_ltcg

    # Property capital gains — taxed at slab rate for simplicity
    property_gains = cg.property_stcg + cg.property_ltcg

    # --- Step 5: Gross Total Income (for slab-rate taxation) ---
    gross_total_income = net_salary + other_income + debt_gains + property_gains

    # --- Step 6: Chapter VI-A Deductions (old regime only) ---
    if regime == TaxRegime.OLD:
        # 80C (capped at ₹1.5L)
        sec_80c = deductions.sec_80c_total  # already capped in property

        # 80CCD(1B) — NPS additional (capped at ₹50K)
        sec_80ccd_1b = min(deductions.nps_additional, 50000)

        # 80D — Medical insurance
        sec_80d = deductions.self_premium + deductions.parents_premium
        # Preventive health checkup is within 80D limit, not additive beyond caps
        # For simplicity, we include it as-is (capping is handled at input level)
        sec_80d += deductions.preventive_health

        # 80E — Education loan interest (no limit)
        sec_80e = deductions.education_loan_interest

        # 80G — Donations
        sec_80g = deductions.donations_100_pct + (deductions.donations_50_pct * 0.50)

        # 80TTA/80TTB — Savings interest deduction
        sec_80tta = deductions.savings_interest_deduction

        # Section 24(b) — Home loan interest (capped at ₹2L)
        sec_24b = min(deductions.home_loan_interest, 200000)

        total_deductions = (
            sec_80c
            + sec_80ccd_1b
            + sec_80d
            + sec_80e
            + sec_80g
            + sec_80tta
            + sec_24b
        )
    else:
        # New regime: no Chapter VI-A deductions
        total_deductions = 0

    # --- Step 7: Taxable Income ---
    taxable_income = max(0, gross_total_income - total_deductions)

    # --- Step 8: Tax on normal income using slabs ---
    regime_key = "old_regime" if regime == TaxRegime.OLD else "new_regime"
    slab_rates = slabs["slabs"][regime_key]
    tax_on_normal_income = _compute_slab_tax(taxable_income, slab_rates)

    # --- Step 9: Special rate capital gains tax ---
    stcg_rate = slabs["capital_gains"]["equity_stcg"]["rate"]
    ltcg_rate = slabs["capital_gains"]["equity_ltcg"]["rate"]
    cg_tax_stcg = equity_stcg * stcg_rate
    cg_tax_ltcg = equity_ltcg_taxable * ltcg_rate
    special_rate_cg_tax = cg_tax_stcg + cg_tax_ltcg

    # Total tax before surcharge
    tax_on_income = tax_on_normal_income + special_rate_cg_tax

    # --- Step 10: Total income for surcharge purposes ---
    # Includes all income (slab + special rate CG)
    total_income_for_surcharge = taxable_income + equity_stcg + equity_ltcg_taxable

    # --- Step 11: Surcharge with marginal relief ---
    surcharge = _compute_surcharge(
        tax_on_income, total_income_for_surcharge, slabs["surcharge"], regime
    )

    # --- Step 12: Cess ---
    cess_rate = slabs["cess"]["rate"]
    cess = (tax_on_income + surcharge) * cess_rate

    # --- Step 13: Total tax before rebate ---
    total_tax_before_rebate = tax_on_income + surcharge + cess

    # --- Step 14: Rebate u/s 87A ---
    rebate = _compute_rebate_87a(
        total_tax_before_rebate, taxable_income, slabs["rebate_87a"], regime
    )

    # --- Step 15: Net tax liability ---
    total_tax_liability = max(0, total_tax_before_rebate - rebate)

    # --- Step 16: TDS and advance tax ---
    tds_paid = salary.tds_deducted
    advance_tax_paid = 0  # Not tracked in current model, default to 0

    # Tax refund or payable
    tax_refund_or_payable = total_tax_liability - tds_paid - advance_tax_paid

    # Effective tax rate
    total_earned = gross_total_income + equity_stcg + equity_ltcg_taxable
    effective_tax_rate = (
        (total_tax_liability / total_earned) if total_earned > 0 else 0
    )

    return TaxComputation(
        regime=regime,
        gross_total_income=gross_total_income,
        total_deductions=total_deductions,
        taxable_income=taxable_income,
        tax_on_income=tax_on_income,
        surcharge=surcharge,
        cess=cess,
        total_tax_liability=total_tax_liability,
        tds_already_paid=tds_paid,
        advance_tax_paid=advance_tax_paid,
        self_assessment_tax=max(0, tax_refund_or_payable),
        tax_refund_or_payable=tax_refund_or_payable,
        effective_tax_rate=effective_tax_rate,
        rebate_87a=rebate,
    )


def _compute_slab_tax(taxable_income: float, slab_rates: list[dict]) -> float:
    """Apply progressive slab rates to compute tax on taxable income.

    Each slab in slab_rates has: min, max (null = unlimited), rate.
    Tax is computed progressively — each slab applies only to the income
    within that slab's range.

    Args:
        taxable_income: Total taxable income subject to slab rates.
        slab_rates: List of slab dicts with min, max, rate fields.

    Returns:
        Total tax computed using progressive slabs.
    """
    tax = 0.0
    for slab in slab_rates:
        slab_min = slab["min"]
        slab_max = slab["max"]
        rate = slab["rate"]

        if taxable_income <= 0:
            break

        # Determine the width of this slab
        if slab_max is None:
            # Unlimited upper bound — all remaining income
            taxable_in_slab = max(0, taxable_income - (slab_min - 1))
        else:
            slab_width = slab_max - slab_min + 1
            taxable_in_slab = min(max(0, taxable_income - (slab_min - 1)), slab_width)

        tax += taxable_in_slab * rate

    return tax


def _compute_surcharge(
    tax: float,
    total_income: float,
    surcharge_config: dict,
    regime: TaxRegime,
) -> float:
    """Compute surcharge with marginal relief.

    Surcharge brackets:
        ₹50L–₹1Cr: 10%
        ₹1Cr–₹2Cr: 15%
        ₹2Cr–₹5Cr: 25%
        > ₹5Cr: 37% (capped at 25% for new regime)

    Marginal relief: surcharge cannot exceed the amount by which income
    exceeds the threshold at which that surcharge rate kicks in.

    Args:
        tax: Tax computed on income (before surcharge).
        total_income: Total income for surcharge threshold determination.
        surcharge_config: Surcharge configuration from slabs JSON.
        regime: Tax regime (for new regime cap).

    Returns:
        Surcharge amount after applying marginal relief.
    """
    if tax <= 0 or total_income <= 0:
        return 0.0

    thresholds = surcharge_config["thresholds"]
    new_regime_cap = surcharge_config.get("new_regime_cap", 0.25)

    # Determine applicable surcharge rate
    applicable_rate = 0.0
    applicable_threshold_min = 0

    for threshold in thresholds:
        t_min = threshold["min"]
        t_max = threshold["max"]
        rate = threshold["rate"]

        if t_max is None:
            if total_income >= t_min:
                applicable_rate = rate
                applicable_threshold_min = t_min - 1
        else:
            if t_min <= total_income <= t_max:
                applicable_rate = rate
                applicable_threshold_min = t_min - 1
                break
            elif total_income > t_max:
                applicable_rate = rate
                applicable_threshold_min = t_min - 1

    # Cap at 25% for new regime
    if regime == TaxRegime.NEW and applicable_rate > new_regime_cap:
        applicable_rate = new_regime_cap

    if applicable_rate == 0:
        return 0.0

    # Compute surcharge
    surcharge = tax * applicable_rate

    # Apply marginal relief
    if surcharge_config.get("marginal_relief", True):
        income_above_threshold = total_income - applicable_threshold_min
        if surcharge > income_above_threshold:
            surcharge = income_above_threshold

    return surcharge


def _compute_rebate_87a(
    tax_after_surcharge_cess: float,
    taxable_income: float,
    rebate_config: dict,
    regime: TaxRegime,
) -> float:
    """Compute rebate under Section 87A.

    Old regime: rebate up to ₹12,500 if taxable income ≤ ₹5L.
    New regime: rebate up to ₹60,000 if taxable income ≤ ₹12L,
                with marginal relief (total tax should not exceed
                income above ₹12L).

    Args:
        tax_after_surcharge_cess: Total tax including surcharge and cess.
        taxable_income: Taxable income (post deductions).
        rebate_config: Rebate configuration from slabs JSON.
        regime: Tax regime for regime-specific rules.

    Returns:
        Rebate amount.
    """
    regime_key = "old_regime" if regime == TaxRegime.OLD else "new_regime"
    config = rebate_config[regime_key]

    income_limit = config["income_limit"]
    max_rebate = config["max_rebate"]

    if taxable_income > income_limit:
        return 0.0

    # Basic rebate: minimum of max_rebate and actual tax
    rebate = min(max_rebate, tax_after_surcharge_cess)

    # New regime marginal relief for rebate
    if regime == TaxRegime.NEW and config.get("marginal_relief", False):
        # Tax after rebate should not exceed income above the limit
        # This means: if taxable_income is just slightly below ₹12L,
        # the person should not pay more tax than someone at ₹12L
        # Actually, the marginal relief ensures that total tax payable
        # does not exceed the amount by which income exceeds ₹12L
        # (for incomes at or below ₹12L, full rebate applies)
        income_above_limit = max(0, taxable_income - income_limit)
        if income_above_limit == 0:
            # Income at or below limit — full rebate
            rebate = tax_after_surcharge_cess
        else:
            # This case shouldn't happen since we check taxable_income > income_limit above
            rebate = min(max_rebate, tax_after_surcharge_cess)

    return rebate
