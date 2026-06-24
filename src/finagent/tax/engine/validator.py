"""Backward-compat shim — the validator lives in ``finagent.tax.validate``.

``tax_generate_itr`` imports ``from finagent.tax.engine.validator import
validate_filing``. This module exists so that import resolves to the real
implementation in the ``validate/`` layer. New code should import from
``finagent.tax.validate`` directly; this shim is removed once callers move
(plan Phase P3).
"""

from finagent.tax.validate import validate_filing

__all__ = ["validate_filing"]
