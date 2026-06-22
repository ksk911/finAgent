"""Calculator — dispatcher for regime-specific tax computation.

Routes to old_regime.py or new_regime.py based on the requested regime.
Each regime module is self-contained with its own deduction and income logic.

Public API:
    - compute_tax(filing, regime, slabs) → TaxComputation
    - load_slabs(assessment_year, regime) → dict
"""

from __future__ import annotations

import json
from pathlib import Path

from finagent.models.tax import TaxComputation, TaxFiling, TaxRegime
from finagent.tax.engine import old_regime, new_regime


def load_slabs(assessment_year: str = "2026-27", regime: TaxRegime | None = None) -> dict:
    """Load tax slab configuration for a specific regime.

    Args:
        assessment_year: The assessment year (default "2026-27").
        regime: If provided, loads the regime-specific file directly.
                If None, loads the legacy combined file for backward compat.

    Returns:
        Dictionary with slab configuration for the requested regime.
    """
    data_dir = Path(__file__).resolve().parent.parent / "data"
    ay_slug = assessment_year.replace("-", "_")

    if regime == TaxRegime.OLD:
        filepath = data_dir / f"old_regime_ay{ay_slug}.json"
    elif regime == TaxRegime.NEW:
        filepath = data_dir / f"new_regime_ay{ay_slug}.json"
    else:
        # Legacy: load combined file (for backward compatibility with tests)
        filepath = data_dir / f"slabs_ay{ay_slug}.json"

    with open(filepath) as f:
        return json.load(f)


def compute_tax(
    filing: TaxFiling,
    regime: TaxRegime,
    slabs: dict | None = None,
) -> TaxComputation:
    """Compute tax liability for a given regime.

    Dispatches to the appropriate regime-specific module.

    Args:
        filing: Complete TaxFiling with income and deduction data.
        regime: Which regime to compute under (OLD or NEW).
        slabs: Optional pre-loaded slab config. If None, loads automatically.
               Can be either regime-specific or legacy combined format.

    Returns:
        A TaxComputation with all intermediate and final values.
    """
    if slabs is None:
        slabs = load_slabs(filing.assessment_year, regime)

    # Handle legacy combined format (has "slabs.old_regime" / "slabs.new_regime" keys)
    if "slabs" in slabs and isinstance(slabs["slabs"], dict) and "old_regime" in slabs["slabs"]:
        slabs = _convert_legacy_slabs(slabs, regime)

    if regime == TaxRegime.OLD:
        return old_regime.compute(filing, slabs)
    else:
        return new_regime.compute(filing, slabs)


def _convert_legacy_slabs(combined: dict, regime: TaxRegime) -> dict:
    """Convert legacy combined slabs format to regime-specific format.

    This allows existing tests that pass the combined slabs dict to
    continue working without changes.
    """
    regime_key = "old_regime" if regime == TaxRegime.OLD else "new_regime"

    converted = {
        "assessment_year": combined["assessment_year"],
        "financial_year": combined["financial_year"],
        "regime": regime_key,
        "slabs": combined["slabs"][regime_key],
        "standard_deduction": combined["standard_deduction"][regime_key],
        "rebate_87a": combined["rebate_87a"][regime_key],
        "surcharge": combined["surcharge"],
        "cess": combined["cess"],
        "deduction_limits": combined.get("deduction_limits", {}),
        "capital_gains": combined.get("capital_gains", {}),
        "special_rates": combined.get("special_rates", {}),
        "house_property": combined.get("house_property", {}),
    }

    # Add max_rate to surcharge from new_regime_cap if present
    if regime == TaxRegime.NEW and "new_regime_cap" in combined["surcharge"]:
        converted["surcharge"] = dict(combined["surcharge"])
        converted["surcharge"]["max_rate"] = combined["surcharge"]["new_regime_cap"]
    elif regime == TaxRegime.OLD:
        converted["surcharge"] = dict(combined["surcharge"])
        # Old regime has no cap — use the highest defined rate
        converted["surcharge"]["max_rate"] = 0.37

    return converted
