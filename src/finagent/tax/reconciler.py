"""Reconciler — cross-references documents and flags discrepancies.

Checks TDS mismatches between Form 16 and AIS, identifies missing income,
detects unclaimed deduction opportunities, and validates data consistency.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from finagent.models.tax import TaxFiling


class IssueSeverity(Enum):
    """Severity levels for reconciliation issues."""

    ERROR = "error"  # Must be resolved before filing
    WARNING = "warning"  # Should review but can proceed
    INFO = "info"  # Optimization suggestion


@dataclass
class Issue:
    """A discrepancy or optimization opportunity found during reconciliation."""

    type: str  # e.g. "tds_mismatch", "missing_income", "deduction_gap"
    severity: IssueSeverity
    message: str
    source_a: str = ""  # e.g. "Form 16"
    source_b: str = ""  # e.g. "AIS"
    amount_difference: float = 0


def reconcile(filing: TaxFiling) -> list[Issue]:
    """Cross-reference all data sources and flag discrepancies.

    Checks:
        - TDS mismatch: Form 16 vs AIS (threshold ₹100)
        - Missing income: AIS income not in uploaded docs
        - Deduction gap: 80C/80D not maxed (info-level)
        - HRA detection: salary has HRA but no claim
        - Multi-employer: combined TDS consistency

    Args:
        filing: A TaxFiling with all available data populated.

    Returns:
        List of Issue objects sorted by severity (errors first).
    """
    # TODO: Implement in task 5.1
    raise NotImplementedError("reconcile() will be implemented in task 5.1")
