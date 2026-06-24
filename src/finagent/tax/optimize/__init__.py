"""Optimize layer — regime selection orchestration.

Runs the compute engine twice (old vs new) and picks the lower liability.
Pure orchestration over the deterministic engine; holds no tax math of its own.

WORKING: re-exports the existing ``regime_optimizer`` implementation so callers
can import from ``tax.optimize`` today. The body is physically re-homed here in
plan Phase P3 (``regime_optimizer.py`` then becomes a shim). No behavior change.
"""

from finagent.tax.regime_optimizer import compare_regimes, get_recommendation_reason

__all__ = ["compare_regimes", "get_recommendation_reason"]
