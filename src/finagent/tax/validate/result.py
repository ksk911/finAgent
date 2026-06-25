"""Structured validation results — the typed surface of the validate layer.

Leaf validators (``validator.py``, ``cbdt_rules_itr*.py``) produce plain
``(errors, warnings)`` string tuples — terse and easy to author. This module
lifts those into Pydantic ``ValidationIssue``/``ValidationResult`` at the layer
boundary so callers (service, MCP, REST, UI) get structured, machine-readable
issues instead of pre-formatted prose.

Enrichment (``rule``/``path``/``category``) is best-effort: ``source`` and
``severity`` are known for free at the boundary; ``rule`` and ``path`` are
parsed opportunistically from the leaf message format and are never
load-bearing — ``message`` is always populated.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Severity = Literal["error", "warning"]
Source = Literal["filing", "json_schema", "cbdt_rules"]
Category = Literal["A", "B", "D"]

# Leaf message formats (Suraj's traceable convention):
#   cbdt_rules:  "CBDT Rule 106: BalTaxPayable ..."   /  "CBDT: ITR1 root ..."
#   json_schema: "ITR → ITR2 → ScheduleS: 'NetSalary' is a required property"
_RULE_RE = re.compile(r"CBDT Rule (\d+)", re.IGNORECASE)
_PATH_RE = re.compile(r"^([\w \-]+(?: → [\w \-]+)+)\s*:")


class ValidationIssue(BaseModel):
    """A single validation finding — one error or warning, with provenance."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    message: str
    severity: Severity
    source: Source
    rule: str | None = None        # CBDT rule number, e.g. "106"
    path: str | None = None        # JSON path, e.g. "ITR → ITR2 → ScheduleS"
    category: Category | None = None  # CBDT category: A=hard reject, B/D=notice

    @classmethod
    def from_message(cls, message: str, severity: Severity, source: Source) -> "ValidationIssue":
        rule = None
        path = None
        category: Category | None = None
        if source == "cbdt_rules":
            m = _RULE_RE.search(message)
            if m:
                rule = m.group(1)
            # The cbdt_rules modules implement Category A (hard-reject) errors;
            # their warnings carry B/D notices.
            category = "A" if severity == "error" else "B"
        elif source == "json_schema":
            m = _PATH_RE.match(message)
            if m:
                path = m.group(1).strip()
        return cls(
            message=message, severity=severity, source=source,
            rule=rule, path=path, category=category,
        )


class ValidationResult(BaseModel):
    """Outcome of one or more validation passes — a flat list of issues."""

    model_config = ConfigDict(extra="forbid")

    issues: list[ValidationIssue] = Field(default_factory=list)

    @classmethod
    def from_strings(
        cls, errors: list[str], warnings: list[str], source: Source
    ) -> "ValidationResult":
        return cls(issues=(
            [ValidationIssue.from_message(m, "error", source) for m in errors]
            + [ValidationIssue.from_message(m, "warning", source) for m in warnings]
        ))

    @property
    def errors(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == "warning"]

    @property
    def is_valid(self) -> bool:
        """True when no blocking errors (warnings are allowed)."""
        return not any(i.severity == "error" for i in self.issues)

    def error_messages(self) -> list[str]:
        return [i.message for i in self.errors]

    def warning_messages(self) -> list[str]:
        return [i.message for i in self.warnings]

    def messages(self) -> tuple[list[str], list[str]]:
        """(error_messages, warning_messages) — bridge for string-level callers."""
        return self.error_messages(), self.warning_messages()

    def merge(self, other: "ValidationResult") -> "ValidationResult":
        return ValidationResult(issues=self.issues + other.issues)
