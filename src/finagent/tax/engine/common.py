"""Shared tax computation utilities used by both regime calculators.

Contains pure math functions with no regime-specific logic:
    - Progressive slab tax computation
    - Surcharge with marginal relief
    - Health & Education cess
    - Section 87A rebate
    - Capital gains tax at special rates
"""

from __future__ import annotations

from finagent.models.tax import TaxRegime


def compute_slab_tax(taxable_income: float, slab_rates: list[dict]) -> float:
    """Apply progressive slab rates to compute tax on taxable income.

    Each slab has: min, max (null = unlimited), rate.
    Tax is computed progressively — each slab applies only to income
    within that slab's range.
    """
    tax = 0.0
    for slab in slab_rates:
        slab_min = slab["min"]
        slab_max = slab["max"]
        rate = slab["rate"]

        if taxable_income <= 0:
            break

        if slab_max is None:
            taxable_in_slab = max(0, taxable_income - (slab_min - 1))
        else:
            slab_width = slab_max - slab_min + 1
            taxable_in_slab = min(max(0, taxable_income - (slab_min - 1)), slab_width)

        tax += taxable_in_slab * rate

    return tax


def compute_surcharge(
    tax: float,
    total_income: float,
    surcharge_config: dict,
) -> float:
    """Compute surcharge with marginal relief.

    Args:
        tax: Tax computed on income (before surcharge).
        total_income: Total income for surcharge threshold determination.
        surcharge_config: Surcharge config with thresholds and max_rate.

    Returns:
        Surcharge amount after marginal relief.
    """
    if tax <= 0 or total_income <= 0:
        return 0.0

    thresholds = surcharge_config["thresholds"]
    max_rate = surcharge_config.get("max_rate", 1.0)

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

    # Apply max rate cap (e.g., 25% for new regime)
    if applicable_rate > max_rate:
        applicable_rate = max_rate

    if applicable_rate == 0:
        return 0.0

    surcharge = tax * applicable_rate

    # Apply marginal relief
    if surcharge_config.get("marginal_relief", True):
        income_above_threshold = total_income - applicable_threshold_min
        if surcharge > income_above_threshold:
            surcharge = income_above_threshold

    return surcharge


def compute_cess(tax_plus_surcharge: float, cess_rate: float) -> float:
    """Compute Health & Education cess."""
    return tax_plus_surcharge * cess_rate


def compute_rebate_87a(
    tax_before_rebate: float,
    taxable_income: float,
    rebate_config: dict,
) -> float:
    """Compute rebate under Section 87A.

    Rebate applies ONLY to tax on normal income (not special rate CG).

    Args:
        tax_before_rebate: Tax on normal income including surcharge + cess.
        taxable_income: Taxable income (post deductions, excludes special rate CG).
        rebate_config: Rebate config with income_limit and max_rebate.

    Returns:
        Rebate amount.
    """
    income_limit = rebate_config["income_limit"]
    max_rebate = rebate_config["max_rebate"]

    if taxable_income > income_limit:
        return 0.0

    rebate = min(max_rebate, tax_before_rebate)

    # New regime marginal relief: full rebate if income <= limit
    if rebate_config.get("marginal_relief", False):
        income_above_limit = max(0, taxable_income - income_limit)
        if income_above_limit == 0:
            rebate = tax_before_rebate

    return rebate


def compute_capital_gains_tax(
    equity_stcg: float,
    equity_ltcg_taxable: float,
    cg_config: dict,
) -> tuple[float, float]:
    """Compute tax on capital gains at special rates.

    Args:
        equity_stcg: Short-term equity capital gains (full amount).
        equity_ltcg_taxable: Long-term equity CG above exemption limit.
        cg_config: Capital gains config with rates.

    Returns:
        Tuple of (stcg_tax, ltcg_tax).
    """
    stcg_rate = cg_config["equity_stcg"]["rate"]
    ltcg_rate = cg_config["equity_ltcg"]["rate"]

    cg_tax_stcg = equity_stcg * stcg_rate
    cg_tax_ltcg = equity_ltcg_taxable * ltcg_rate

    return cg_tax_stcg, cg_tax_ltcg


def compute_ltcg_taxable(equity_ltcg_total: float, cg_config: dict) -> float:
    """Apply LTCG exemption limit and return taxable portion."""
    exemption = cg_config["equity_ltcg"]["exemption_limit"]
    return max(0, equity_ltcg_total - exemption)
