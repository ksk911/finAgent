"""Tax computation and filing package for Arth's digital CA.

Modules:
    assembler — Merges all data sources into a TaxFiling.
    regime_optimizer — Compares old vs new regime, recommends optimal.
    reconciler — Cross-references documents, flags discrepancies.
    engine.calculator — Slab-based tax computation logic.
"""

from finagent.tax.assembler import assemble
from finagent.tax.regime_optimizer import compare_regimes
from finagent.tax.reconciler import reconcile

__all__ = ["assemble", "compare_regimes", "reconcile"]
