"""Reconcile layer — discrepancy detection, ADVISORY only.

Cross-references the WORKING filing for internal inconsistencies and emits
``Issue`` objects. The agent acts on these; reconciliation never mutates data.

This is the home of ``Issue`` / ``IssueSeverity`` (migrated from the legacy
``tax/reconciler.py``, which now re-exports them for backward compatibility).

Scope today: pure checks computable from the ``TaxFiling`` alone (deduction
over-limits, internal TDS consistency, unconfirmed sections). Source-vs-filing
cross-checks (Form 16 ↔ AIS) require the assembler to carry source provenance
and land alongside that work.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from finagent.models.tax import TaxFiling


class IssueSeverity(Enum):
    """Severity levels for reconciliation issues."""

    ERROR = "error"      # Must be resolved before filing
    WARNING = "warning"  # Should review but can proceed
    INFO = "info"        # Optimization / status note


@dataclass
class Issue:
    """A discrepancy or optimization opportunity found during reconciliation."""

    type: str
    severity: IssueSeverity
    message: str
    source_a: str = ""
    source_b: str = ""
    amount_difference: float = 0


_SEC_80C_LIMIT = 150_000.0
_SEC_80CCD_1B_LIMIT = 50_000.0
_SEC_80C_COMPONENTS = (
    "epf_contribution", "ppf_contribution", "elss_investment", "life_insurance",
    "nsc", "tuition_fees", "home_loan_principal", "sukanya_samriddhi", "tax_saver_fd",
)
_SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


def reconcile(filing: TaxFiling) -> list[Issue]:
    """Return advisory issues found on the working filing (pure checks)."""
    issues: list[Issue] = []
    d = filing.deductions

    # 80C invested over the statutory cap (engine caps it anyway — inform).
    sec_80c = sum(getattr(d, f, 0) or 0 for f in _SEC_80C_COMPONENTS)
    if sec_80c > _SEC_80C_LIMIT:
        issues.append(Issue(
            type="deduction_over_limit",
            severity=IssueSeverity.WARNING,
            message=(f"80C investments ₹{sec_80c:,.0f} exceed the "
                     f"₹{_SEC_80C_LIMIT:,.0f} cap; only ₹{_SEC_80C_LIMIT:,.0f} "
                     f"is deductible."),
            amount_difference=sec_80c - _SEC_80C_LIMIT,
        ))

    # 80CCD(1B) additional NPS over its ₹50k cap.
    if (d.nps_additional or 0) > _SEC_80CCD_1B_LIMIT:
        issues.append(Issue(
            type="deduction_over_limit",
            severity=IssueSeverity.WARNING,
            message=(f"80CCD(1B) NPS ₹{d.nps_additional:,.0f} exceeds the "
                     f"₹{_SEC_80CCD_1B_LIMIT:,.0f} cap."),
            amount_difference=d.nps_additional - _SEC_80CCD_1B_LIMIT,
        ))

    # Internal TDS consistency: salary TDS on the salary record vs the
    # top-level salary-TDS total used for the refund calc.
    sal_tds = filing.salary.tds_deducted or 0
    top_tds = filing.tds_salary or 0
    if sal_tds and top_tds and abs(sal_tds - top_tds) > 1:
        issues.append(Issue(
            type="tds_mismatch",
            severity=IssueSeverity.WARNING,
            message=(f"Salary TDS on Form 16 (₹{sal_tds:,.0f}) differs from the "
                     f"recorded salary-TDS total (₹{top_tds:,.0f})."),
            source_a="form_16", source_b="filing",
            amount_difference=abs(sal_tds - top_tds),
        ))

    # Non-zero sections still awaiting Arth's verification.
    for sec in filing.get_unconfirmed_sections():
        issues.append(Issue(
            type="unconfirmed_section",
            severity=IssueSeverity.INFO,
            message=f"Section '{sec}' has data but is not yet confirmed.",
        ))

    issues.sort(key=lambda i: _SEVERITY_ORDER[i.severity.value])
    return issues


__all__ = ["reconcile", "Issue", "IssueSeverity"]
