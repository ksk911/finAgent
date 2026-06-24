"""Validate layer — pre-export checks.

The real implementation is the CBDT two-layer validator in
``finagent.tax.engine.validator`` (filing-level + ITR-JSON-schema). This layer
package re-exports it so the rest of the codebase imports validation from the
``tax/validate`` layer per the architecture; ``engine/validator.py`` is its
physical home until the P3 re-home.

- ``validate_filing(filing) -> (errors, warnings)`` — pre-JSON filing checks.
- ``validate_itr_json(itr_json, form) -> (errors, warnings)`` — CBDT schema check.
"""

from finagent.tax.engine.validator import (
    validate_filing,
    validate_itr_json,
    validate_cbdt_rules,
)

__all__ = ["validate_filing", "validate_itr_json", "validate_cbdt_rules"]
