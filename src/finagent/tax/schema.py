"""Single source of truth for the tax-filing data schema.

Exposes the FULL editable schema in one place: every section, its fields,
current values, read-only vs editable status, confirmation state, and — most
importantly — *how* to edit each field (which existing ``tax_*`` tool and
parameters). This is the "one schema tool" backing:

- the ``/tax`` app endpoint (schema for the UI), and
- the schema introspection exposed to the agent.

Pure: reads ``SECTION_FIELD_MAP`` + a ``TaxFiling``. No I/O, no LLM, no DB.

Editing is done through the EXISTING ``tax_*`` tools — this module does not
write. It only describes what exists and points at the right editor. The
``how_to_edit`` map is the contract the edit-tool cleanup (plan P6) tightens.
"""

from __future__ import annotations

from finagent.models.tax import (
    SECTION_FIELD_MAP,
    TaxFiling,
    get_non_zero_fields_for_section,
)
from finagent.tax.contracts import (
    ConfirmWith,
    FieldSchema,
    HowToEdit,
    LayerInfo,
    SectionSchema,
    TaxSchema,
)

# Maps each section to the existing edit surface. `tool=None` marks a section
# not yet chat-editable (sourced from documents / API) — a known gap that the
# edit-tool cleanup closes. Honest by design: the schema surfaces the gaps.
_EDIT_GUIDE: dict[str, dict] = {
    "interest":   {"tool": "tax_update_filing", "input_type": "interest"},
    "capgains":   {"tool": "tax_update_filing", "input_type": "capital_gains"},
    "deductions": {"tool": "tax_update_filing", "input_type": "deductions"},
    "house":      {"tool": "tax_update_filing", "input_type": "rent",
                   "note": "partial; full per-property editing via /tax/house-property"},
    "dividends":  {"tool": "tax_update_filing", "input_type": "other_income"},
    "crypto":     {"tool": "tax_update_filing", "input_type": "other_income"},
    "freelance":  {"tool": "tax_update_filing", "input_type": "other_income"},
    "winnings":   {"tool": "tax_update_filing", "input_type": "other_income"},
    "salary":     {"tool": "tax_update_filing", "input_type": "salary",
                   "note": "employer name/address/TAN editable; salary amounts from Form 16 or manual"},
    "tds":        {"tool": None,
                   "note": "from AIS / 26AS; chat edit lands in P6"},
    "foreign_assets": {"tool": "tax_update_field", "input_type": "foreign_assets",
                       "note": "Schedule FA disclosure — pass section='foreign_assets', value={custodial_accounts: [...], ...}"},
}

_LAYERS = {
    "source":  {"store": "tax_documents.extraction_json", "access": "read-only",
                "how": "tax_get_source_data", "note": "raw parsed docs; never edited"},
    "working": {"store": "tax_filings.data", "access": "read-write",
                "how": "tax_update_filing", "note": "editing a value unconfirms its section"},
}


def _read_values(filing: TaxFiling, spec: dict) -> dict:
    """Return current ``{field: value}`` for a section spec (pure read)."""
    if spec.get("type") == "property_list":
        props = filing.house_property.properties
        return {
            f"{f}[{i}]": getattr(p, f, None)
            for i, p in enumerate(props)
            for f in spec["fields"]
        }
    if spec["model_path"] is None:
        return {f: getattr(filing, f, None) for f in spec["fields"]}
    obj = getattr(filing, spec["model_path"], None)
    return {f: getattr(obj, f, None) for f in spec["fields"]} if obj else {}


def _section_model(filing: TaxFiling | None, section: str) -> SectionSchema:
    """Build the typed schema for one section (validated on construction)."""
    spec = SECTION_FIELD_MAP[section]
    guide = _EDIT_GUIDE.get(section, {})
    editable = guide.get("tool") is not None
    values = _read_values(filing, spec) if filing else {}
    extra: dict = {}
    # Surface employer count for salary section so agent knows multiple Form 16s are present
    if section == "salary" and filing and filing.employer_salaries:
        extra["employers"] = [
            {"name": s.employer_name, "tan": s.employer_tan, "gross_salary": s.gross_salary}
            for s in filing.employer_salaries
        ]
    return SectionSchema(
        section=section,
        model_path=spec.get("model_path"),
        type=spec.get("type", "scalar"),
        editable=editable,
        confirmed=bool(filing and section in filing.section_confirmations),
        non_zero_fields=get_non_zero_fields_for_section(filing, section) if filing else [],
        fields=[
            FieldSchema(name=f, value=values.get(f), editable=editable)
            for f in spec["fields"]
        ],
        how_to_edit=HowToEdit(**guide),
        extra=extra,
    )


def describe_section(filing: TaxFiling | None, section: str) -> dict:
    """Describe one section: fields, values, editability, confirm status (dict at the boundary)."""
    return _section_model(filing, section).model_dump()


def describe_schema(filing: TaxFiling | None = None) -> dict:
    """Return the full schema + how-to-edit guide as a validated `TaxSchema`, dict-serialized.

    With ``filing`` it includes current values, non-zero fields, and confirm
    status; without it, the static shape only.
    """
    schema = TaxSchema(
        assessment_year=getattr(filing, "assessment_year", None),
        layers={k: LayerInfo(**v) for k, v in _LAYERS.items()},
        sections=[_section_model(filing, s) for s in SECTION_FIELD_MAP],
        confirm_with=ConfirmWith(
            tool="tax_confirm_section",
            note="verify a section's non-zero fields; required before ITR export",
        ),
    )
    return schema.model_dump()


__all__ = ["describe_schema", "describe_section"]
