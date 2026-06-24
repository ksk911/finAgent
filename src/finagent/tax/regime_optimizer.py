"""Regime optimizer — compares old vs new tax regime for optimal savings.

Computes tax liability under both regimes and recommends the one that
results in lower total tax liability for the user.
"""

from __future__ import annotations

from finagent.models.tax import TaxFiling, TaxRegime
from finagent.tax.compute_engine.gate import Mode, gated
from finagent.tax.engine.calculator import compute_tax, load_slabs


def compare_regimes(filing: TaxFiling, mode: Mode = "preview") -> TaxFiling:
    """Compute tax under both regimes and set recommendation.

    Runs the tax engine for old regime (with Chapter VI-A deductions) and
    new regime (lower slabs, fewer deductions). Sets recommended_regime
    and savings_from_recommendation on the filing.

    Args:
        filing: A TaxFiling with income and deduction data populated.
        mode: ``"preview"`` (default) computes on the working layer as-is —
            for the live regime comparison during reconciliation. ``"final"``
            requires every non-zero section to be confirmed and raises
            ``UnconfirmedDataError`` otherwise — use when producing the filed
            return. The filed tax number must only come from confirmed data.

    Returns:
        The same TaxFiling with old_regime, new_regime, recommended_regime,
        and savings_from_recommendation fields populated.
    """
    # Confirmed-data gate: no-op in preview, raises in final if unconfirmed.
    gated(filing, mode)

    slabs = load_slabs(filing.assessment_year)

    old_computation = compute_tax(filing, TaxRegime.OLD, slabs)
    new_computation = compute_tax(filing, TaxRegime.NEW, slabs)

    filing.old_regime = old_computation
    filing.new_regime = new_computation

    old_tax = old_computation.total_tax_liability
    new_tax = new_computation.total_tax_liability

    if old_tax <= new_tax:
        filing.recommended_regime = TaxRegime.OLD
        filing.savings_from_recommendation = new_tax - old_tax
    else:
        filing.recommended_regime = TaxRegime.NEW
        filing.savings_from_recommendation = old_tax - new_tax

    return filing


def get_recommendation_reason(filing: TaxFiling) -> str:
    """Generate a 1-2 sentence explanation of why the recommended regime wins.

    Must be called after compare_regimes() has populated the filing's
    old_regime, new_regime, and recommended_regime fields.

    Args:
        filing: A TaxFiling that has already been processed by compare_regimes().

    Returns:
        A human-readable explanation string for the regime recommendation.

    Raises:
        ValueError: If compare_regimes() has not been called on this filing.
    """
    if filing.recommended_regime is None or filing.old_regime is None or filing.new_regime is None:
        raise ValueError(
            "compare_regimes() must be called before get_recommendation_reason()"
        )

    savings = filing.savings_from_recommendation
    old_deductions = filing.old_regime.total_deductions
    recommended = filing.recommended_regime

    if recommended == TaxRegime.OLD:
        # Old regime wins because deductions outweigh slab advantage
        deductions_str = _format_inr(old_deductions)
        savings_str = _format_inr(savings)
        return (
            f"Your deductions of {deductions_str} make the old regime cheaper "
            f"by {savings_str}."
        )
    else:
        # New regime wins because lower slabs outweigh lost deductions
        savings_str = _format_inr(savings)
        if old_deductions > 0:
            deductions_str = _format_inr(old_deductions)
            return (
                f"Even with deductions of {deductions_str}, the new regime's lower "
                f"slab rates save you {savings_str}."
            )
        else:
            return (
                f"With minimal deductions, the new regime's lower slab rates "
                f"save you {savings_str}."
            )


def _format_inr(amount: float) -> str:
    """Format an amount in Indian shorthand (₹1.25L, ₹22,800).

    Args:
        amount: The amount in rupees.

    Returns:
        Formatted string with ₹ prefix.
    """
    if amount >= 100000:
        lakhs = amount / 100000
        # Use up to 2 decimal places, stripping trailing zeros
        formatted = f"{lakhs:.2f}".rstrip("0").rstrip(".")
        return f"₹{formatted}L"
    else:
        # Format with commas for amounts under 1 lakh
        return f"₹{amount:,.0f}"
