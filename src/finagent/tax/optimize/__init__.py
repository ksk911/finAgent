"""Optimize layer — regime selection orchestration.

Runs the compute engine twice (old vs new) and picks the lower liability.
Pure orchestration over the deterministic engine; holds no tax math of its own.
"""

from __future__ import annotations

from finagent.models.tax import TaxFiling, TaxRegime
from finagent.tax.compute_engine.gate import Mode, gated
from finagent.tax.engine.calculator import compute_tax, load_slabs


def compare_regimes(filing: TaxFiling, mode: Mode = "preview") -> TaxFiling:
    """Compute tax under both regimes and set recommendation.

    ``"preview"`` computes on working data as-is (live comparison during chat).
    ``"final"`` requires all non-zero sections confirmed (raises UnconfirmedDataError)
    — use when producing the filed return.
    """
    gated(filing, mode)

    slabs = load_slabs(filing.assessment_year)
    old_computation = compute_tax(filing, TaxRegime.OLD, slabs)
    new_computation = compute_tax(filing, TaxRegime.NEW, slabs)

    filing.old_regime = old_computation
    filing.new_regime = new_computation

    old_tax = old_computation.total_tax_liability
    new_tax = new_computation.total_tax_liability

    if filing.preferred_regime is not None:
        # User has explicitly chosen a regime — honor it.
        # Still compute savings vs the alternative so the UI can show the cost/benefit.
        filing.recommended_regime = filing.preferred_regime
        alt_tax = new_tax if filing.preferred_regime == TaxRegime.OLD else old_tax
        chosen_tax = old_tax if filing.preferred_regime == TaxRegime.OLD else new_tax
        filing.savings_from_recommendation = chosen_tax - alt_tax  # negative = costs more than auto
    elif old_tax <= new_tax:
        filing.recommended_regime = TaxRegime.OLD
        filing.savings_from_recommendation = new_tax - old_tax
    else:
        filing.recommended_regime = TaxRegime.NEW
        filing.savings_from_recommendation = old_tax - new_tax

    return filing


def get_recommendation_reason(filing: TaxFiling) -> str:
    """One-two sentence explanation of why the recommended regime wins.

    Must be called after compare_regimes() has populated old_regime/new_regime/
    recommended_regime. Raises ValueError otherwise.
    """
    if filing.recommended_regime is None or filing.old_regime is None or filing.new_regime is None:
        raise ValueError("compare_regimes() must be called before get_recommendation_reason()")

    savings = filing.savings_from_recommendation
    old_deductions = filing.old_regime.total_deductions
    recommended = filing.recommended_regime

    if recommended == TaxRegime.OLD:
        return (
            f"Your deductions of {_fmt(old_deductions)} make the old regime cheaper "
            f"by {_fmt(savings)}."
        )
    else:
        if old_deductions > 0:
            return (
                f"Even with deductions of {_fmt(old_deductions)}, the new regime's lower "
                f"slab rates save you {_fmt(savings)}."
            )
        return f"With minimal deductions, the new regime's lower slab rates save you {_fmt(savings)}."


def _fmt(amount: float) -> str:
    if amount >= 100_000:
        return f"₹{amount / 100_000:.2f}".rstrip("0").rstrip(".") + "L"
    return f"₹{amount:,.0f}"


__all__ = ["compare_regimes", "get_recommendation_reason"]
