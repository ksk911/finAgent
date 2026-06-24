"""Backward-compat shim — reconciliation moved to ``finagent.tax.reconcile``.

``Issue``, ``IssueSeverity``, and ``reconcile`` now live in the ``reconcile/``
layer package (their proper home). This module re-exports them so existing
imports (e.g. ``from finagent.tax.reconciler import reconcile`` in the MCP
tools) keep working during the migration. New code should import from
``finagent.tax.reconcile`` directly.
"""

from finagent.tax.reconcile import Issue, IssueSeverity, reconcile

__all__ = ["Issue", "IssueSeverity", "reconcile"]
