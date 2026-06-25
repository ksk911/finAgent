"""Validate layer — pre-export checks (OUTPUT gate, distinct from COMPUTE).

This layer answers "is this filing fileable?" — a policy concern separate from
the deterministic number-crunching in ``tax/engine``. It owns the CBDT
two-layer validation and exposes it through the structured ``ValidationResult``
surface (see ``result.py``):

- ``validate_filing(filing) -> ValidationResult`` — filing-level checks
  (personal info, income sanity, ITR-form eligibility) before JSON generation.
- ``validate_itr_json(itr_json, form) -> ValidationResult`` — generated ITR
  JSON against the official CBDT draft-04 JSON Schema.
- ``validate_cbdt_rules(itr_json, form) -> ValidationResult`` — CBDT
  Category A business rules (portal hard-rejects).

Errors block export; warnings are informational. The leaf validators in
``validator.py`` / ``cbdt_rules_itr*.py`` keep producing ``(errors, warnings)``
string tuples; this boundary lifts them to ``ValidationResult``.
"""

from finagent.models.tax import TaxFiling
from finagent.tax.validate import validator as _validator
from finagent.tax.validate.result import (
    ValidationIssue,
    ValidationResult,
)


def validate_filing(filing: TaxFiling) -> ValidationResult:
    errors, warnings = _validator.validate_filing(filing)
    return ValidationResult.from_strings(errors, warnings, source="filing")


def validate_itr_json(itr_json: dict, itr_form: str) -> ValidationResult:
    errors, warnings = _validator.validate_itr_json(itr_json, itr_form)
    return ValidationResult.from_strings(errors, warnings, source="json_schema")


def validate_cbdt_rules(itr_json: dict, itr_form: str) -> ValidationResult:
    errors, warnings = _validator.validate_cbdt_rules(itr_json, itr_form)
    return ValidationResult.from_strings(errors, warnings, source="cbdt_rules")


__all__ = [
    "validate_filing",
    "validate_itr_json",
    "validate_cbdt_rules",
    "ValidationResult",
    "ValidationIssue",
]
