"""Output layer — serialization only, ZERO tax decisions.

Turns a computed ``TaxFiling`` into the ITR JSON for portal upload. Makes no
tax determinations — those belong to ``compute_engine``.

WORKING: re-exports the existing ITR builders (currently under ``tax/engine/``)
so callers can import from ``tax.output`` today. The builders are physically
re-homed here in plan Phase P3. No behavior change.
"""

from finagent.tax.engine.itr1_builder import build_itr1_json
from finagent.tax.engine.itr2_builder import build_itr2_json

__all__ = ["build_itr1_json", "build_itr2_json"]
