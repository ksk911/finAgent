"""Pydantic contracts for the tax **interfaces** (boundaries).

Taxation is precise work — data crossing a boundary (agent tool input, REST
input, schema output) must be structurally validated, not trusted. These
Pydantic v2 models are the tight, single-source definitions for those
boundaries. They reuse the domain constants (`VALID_VERDICTS`, `VALID_SOURCES`,
`SECTION_FIELD_MAP`, `CONFIRMABLE_SECTIONS`) so the contract can never drift
from the model.

Scope (deliberate): **interfaces only** for now. The domain model
(`models/tax.py` dataclasses) is NOT converted here — that migration has wide
blast radius (the serializer walks `dataclasses.fields`) and is a separate
later step. Boundaries serialize to plain dicts via `.model_dump()`, so adding
these is additive and non-breaking.

Input models use `extra="forbid"` — unknown keys are rejected, not silently
dropped (precision over leniency).
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from finagent.models.tax import (
    CONFIRMABLE_SECTIONS,
    SECTION_FIELD_MAP,
    VALID_SOURCES,
    VALID_VERDICTS,
)

# ---------------------------------------------------------------------------
# Input contracts (validated at the boundary, before any write)
# ---------------------------------------------------------------------------


class FieldUpdate(BaseModel):
    """A single edit to one field of one section (working layer)."""

    model_config = ConfigDict(extra="forbid")

    section: str
    field: str
    value: float

    @model_validator(mode="after")
    def _field_belongs_to_section(self) -> "FieldUpdate":
        spec = SECTION_FIELD_MAP.get(self.section)
        if spec is None:
            raise ValueError(
                f"unknown section '{self.section}'. "
                f"Valid: {', '.join(SECTION_FIELD_MAP)}"
            )
        if self.field not in spec["fields"]:
            raise ValueError(
                f"field '{self.field}' is not valid for section '{self.section}'. "
                f"Valid: {', '.join(spec['fields'])}"
            )
        return self


class FieldJudgementInput(BaseModel):
    """One field's verification judgement (for confirming a section)."""

    model_config = ConfigDict(extra="forbid")

    field: str
    verdict: str
    source: str = ""
    note: str = ""

    @field_validator("verdict")
    @classmethod
    def _verdict_valid(cls, v: str) -> str:
        if v not in VALID_VERDICTS:
            raise ValueError(f"verdict must be one of {', '.join(VALID_VERDICTS)}")
        return v

    @field_validator("source")
    @classmethod
    def _source_valid(cls, v: str) -> str:
        if v and v not in VALID_SOURCES:
            raise ValueError(f"source must be one of {', '.join(VALID_SOURCES)}")
        return v

    @model_validator(mode="after")
    def _note_required_for_judgement_calls(self) -> "FieldJudgementInput":
        if self.verdict in ("flagged", "calculated") and not self.note.strip():
            raise ValueError(
                f"verdict '{self.verdict}' requires a non-empty note explaining the reasoning"
            )
        return self


class SectionConfirmInput(BaseModel):
    """Confirm one section: a judgement per non-zero field + a summary."""

    model_config = ConfigDict(extra="forbid")

    section: str
    judgements: list[FieldJudgementInput]
    summary: str

    @field_validator("section")
    @classmethod
    def _section_confirmable(cls, v: str) -> str:
        if v not in CONFIRMABLE_SECTIONS:
            raise ValueError(f"section must be one of {', '.join(CONFIRMABLE_SECTIONS)}")
        return v

    @field_validator("summary")
    @classmethod
    def _summary_non_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("summary is required (one-line verification outcome)")
        return v

    @field_validator("judgements")
    @classmethod
    def _judgements_non_empty(cls, v: list) -> list:
        if not v:
            raise ValueError("judgements must be a non-empty list")
        return v


# ---------------------------------------------------------------------------
# Output contract (the schema-exposure shape)
# ---------------------------------------------------------------------------


class HowToEdit(BaseModel):
    """Where/how to edit a section — points at the existing edit tool."""

    tool: Optional[str] = None
    input_type: Optional[str] = None
    note: Optional[str] = None


class FieldSchema(BaseModel):
    name: str
    value: Any = None
    editable: bool


class SectionSchema(BaseModel):
    section: str
    model_path: Optional[str] = None
    type: str = "scalar"
    editable: bool
    confirmed: bool
    non_zero_fields: list[str] = []
    fields: list[FieldSchema]
    how_to_edit: HowToEdit = HowToEdit()
    extra: dict = Field(default_factory=dict)


class LayerInfo(BaseModel):
    store: str
    access: str
    how: str
    note: str = ""


class ConfirmWith(BaseModel):
    tool: str
    note: str = ""


class TaxSchema(BaseModel):
    """The full schema-exposure contract returned by `tax.schema.describe_schema`."""

    assessment_year: Optional[str] = None
    layers: dict[str, LayerInfo]
    sections: list[SectionSchema]
    confirm_with: ConfirmWith


__all__ = [
    "FieldUpdate",
    "FieldJudgementInput",
    "SectionConfirmInput",
    "HowToEdit",
    "FieldSchema",
    "SectionSchema",
    "LayerInfo",
    "ConfirmWith",
    "TaxSchema",
]
