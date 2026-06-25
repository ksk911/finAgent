"""Backward-compat shim — regime optimizer moved to ``finagent.tax.optimize``.

New code should import from ``finagent.tax.optimize`` directly.
"""

from finagent.tax.optimize import compare_regimes, get_recommendation_reason

__all__ = ["compare_regimes", "get_recommendation_reason"]
