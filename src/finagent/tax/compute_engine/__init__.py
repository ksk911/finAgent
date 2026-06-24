"""Deterministic tax compute engine — the PURE, confirmed-input-only layer.

No LLM, no I/O, no DB. The only place the filed tax number is produced.

Today this thinly re-exports the existing ``finagent.tax.engine`` calculators
so new callers can import from ``compute_engine`` immediately; the calculator
bodies are re-homed here in plan Phase P3 (at which point ``tax/engine/``
becomes a back-compat shim). The ``gate`` enforces the confirmed-data
invariant — see ``gate.py``.

See ``tax/ARCHITECTURE.md`` and ``docs/TAX_AGENT_PLAN.md``.
"""

from finagent.tax.compute_engine.gate import (
    Mode,
    UnconfirmedDataError,
    confirmed_view,
    gated,
)
from finagent.tax.engine.calculator import compute_tax, load_slabs

__all__ = [
    "compute_tax",
    "load_slabs",
    "confirmed_view",
    "gated",
    "UnconfirmedDataError",
    "Mode",
]
