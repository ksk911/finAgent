"""CBDT e-Filing Validation Rules for ITR-2 (AY 2026-27).

Reference: CBDT ITR-2 Validation Rules (to be added to src/finagent/tax/data/)

Categories:
  A = Return will NOT be allowed to be uploaded (hard reject)
  B = Upload allowed but taxpayer informed of possible defect u/s 139(9)
  D = Upload allowed but deduction/claim may not be entertained

TODO: Implement once ITR-2 validation rules PDF is obtained from the portal.
Key areas unique to ITR-2:
  - Schedule CG arithmetic (STCG + LTCG totals per asset class)
  - Schedule 112A per-ISIN consistency (buy/sell/holding period)
  - Schedule BP (F&O turnover vs profit consistency, 44ADA presumptive)
  - Schedule VDA (crypto flat 30%, no set-off, no deductions except cost)
  - Schedule HP (multi-property arithmetic, NAV computation)
  - Schedule S (salary computation — shared with ITR-1)
  - Schedule VIA (deduction caps — shared with ITR-1)
  - PartB_TI / PartB_TTI (tax computation arithmetic — shared with ITR-1)
  - ScheduleTDS / ScheduleIT (taxes paid consistency — shared with ITR-1)
"""

from __future__ import annotations

import logging

log = logging.getLogger("finagent.tax.validator.cbdt_itr2")


def validate(itr_json: dict) -> tuple[list[str], list[str]]:
    """Validate ITR-2 JSON against CBDT Category A business rules.

    Returns:
        Tuple of (errors, warnings).
        - errors: Category A violations (portal will reject).
        - warnings: Category B/D violations (portal accepts with notice).
    """
    errors: list[str] = []
    warnings: list[str] = []

    itr2 = itr_json.get("ITR", {}).get("ITR2", {})
    if not itr2:
        errors.append("CBDT: ITR2 root node not found in JSON.")
        return errors, warnings

    # TODO: Implement ITR-2 specific rules
    warnings.append(
        "CBDT business rules for ITR-2 are partially implemented. "
        "Schema validation (Layer 2) still applies."
    )

    log.info(
        "validate: %d errors, %d warnings (partial implementation)",
        len(errors), len(warnings),
    )
    return errors, warnings


# ---------------------------------------------------------------------------
# TODO: ITR-2 Category A rules to implement
# ---------------------------------------------------------------------------
#
# SCHEDULE CG (Capital Gains):
#   - Total STCG = sum of equity STCG + debt STCG + property STCG + other STCG
#   - Total LTCG = sum of equity LTCG + debt LTCG + property LTCG + gold LTCG
#   - LTCG 112A exempt amount ≤ ₹1,25,000
#   - LTCG 112A = Sale consideration - Cost of acquisition (per ISIN)
#   - Holding period classification (< 12 months = STCG for equity)
#   - Property CG: cost of improvement only if held > 2 years
#   - Grandfathering: pre-2018 equity FMV as on 31-Jan-2018
#
# SCHEDULE 112A (Per-ISIN LTCG):
#   - Each entry must have valid ISIN format
#   - Sale value ≥ 0, Cost of acquisition ≥ 0
#   - Total of all entries = LTCG 112A reported in Schedule CG
#
# SCHEDULE BP (Business/Professional):
#   - F&O: turnover must be reported if profit/loss claimed
#   - 44ADA: deemed profit = 50% of gross receipts (or higher if declared)
#   - Receipts < ₹75L for 44ADA eligibility
#   - Audit u/s 44AB if turnover > ₹10 Cr
#
# SCHEDULE VDA (Crypto/Virtual Digital Assets):
#   - Flat 30% tax on (sale - cost)
#   - No deductions other than cost of acquisition
#   - No set-off of VDA loss against other income
#   - TDS 194S: 1% on transfers > ₹50K
#
# SCHEDULE HP (House Property):
#   - Self-occupied: Annual value = 0
#   - Let-out: NAV = Rent - Municipal Tax, Std deduction = 30% of NAV
#   - Self-occupied interest ≤ ₹2L (old regime), = 0 (new regime)
#   - Let-out interest: no cap
#   - Total HP income = sum of individual property incomes
#
# SHARED WITH ITR-1 (to be extracted into common module):
#   - Salary arithmetic (Rules 59-63 equivalent)
#   - Deduction caps (80C, 80D, 80TTA, etc.)
#   - New regime restrictions
#   - Tax computation arithmetic
#   - Taxes paid consistency
#   - Rebate 87A eligibility
