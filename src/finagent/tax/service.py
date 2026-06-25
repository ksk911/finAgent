"""Application service — the single backend surface for tax operations.

Both the REST endpoints (``api/tax.py``) and the MCP tools (``tax_tools.py``)
are thin adapters over these functions. **Agent capabilities ⊆ backend
capabilities by construction**: both surfaces call the same service; the MCP
layer simply exposes a subset. They can no longer drift (the drift here is what
caused the earlier export-gate gap).

The service returns plain domain data (``TaxFiling`` + small result objects).
It contains NO transport types (no HTTP/MCP) — each adapter formats the result
for its own transport (HTTP JSON vs MCP envelope).
"""

from __future__ import annotations

import logging

from pydantic import BaseModel, ConfigDict, Field

from finagent.models.tax import SECTION_FIELD_MAP, TaxFiling
from finagent.tax.compute_engine.gate import Mode
from finagent.tax.optimize import compare_regimes, get_recommendation_reason
from finagent.tax.reconcile import Issue, reconcile
from finagent.tax.validate.result import ValidationResult
from finagent.storage.tax_ops import (
    get_tax_filing,
    list_tax_documents,
    save_tax_filing,
)

log = logging.getLogger("finagent.tax.service")


class FilingNotFound(Exception):
    """Raised when no tax filing exists for (user, assessment_year)."""

    def __init__(self, assessment_year: str):
        self.assessment_year = assessment_year
        super().__init__(f"No tax filing found for AY {assessment_year}")


class NotComputed(Exception):
    """Raised when ITR generation is attempted before tax_compute has run."""

    def __init__(self, status: str):
        self.status = status
        super().__init__(f"Filing status is '{status}' — run compute first")


class UnconfirmedSections(Exception):
    """Raised when ITR generation is attempted with unconfirmed sections."""

    def __init__(self, sections: list[str]):
        self.sections = sections
        super().__init__("Unconfirmed section(s): " + ", ".join(sections))


class ValidationFailed(Exception):
    """Raised when pre-export (filing-level) validation finds blocking errors."""

    def __init__(self, result: "ValidationResult"):
        self.result = result
        super().__init__("; ".join(result.error_messages()))

    @property
    def errors(self) -> list[str]:
        return self.result.error_messages()

    @property
    def warnings(self) -> list[str]:
        return self.result.warning_messages()


class ITRBuildError(Exception):
    """Raised when the ITR JSON builder fails unexpectedly."""

    def __init__(self, itr_form: str, detail: str):
        self.itr_form = itr_form
        self.detail = detail
        super().__init__(f"Failed to generate {itr_form} JSON: {detail}")


class SchemaInvalid(Exception):
    """Raised when the built ITR JSON fails CBDT JSON-schema / business-rule checks."""

    def __init__(self, itr_form: str, result: "ValidationResult"):
        self.itr_form = itr_form
        self.result = result
        super().__init__(
            f"{itr_form} JSON failed portal validation ({len(result.errors)} error(s))"
        )

    @property
    def errors(self) -> list[str]:
        return self.result.error_messages()

    @property
    def warnings(self) -> list[str]:
        return self.result.warning_messages()


class ComputeResult(BaseModel):
    """Outcome of a compute run — the filing plus advisory issues and reason."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    filing: TaxFiling
    issues: list[Issue] = Field(default_factory=list)
    reason: str = ""


class GenerateResult(BaseModel):
    """Outcome of ITR generation — the built JSON plus form, warnings, link."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    itr_form: str
    itr_json: dict
    warnings: list[str] = Field(default_factory=list)
    download_path: str = ""


class SourceData(BaseModel):
    """Raw read-only SOURCE extractions for a filing (most-recent per type)."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    form16: dict | None = None
    ais: dict | None = None
    other: list[dict] = Field(default_factory=list)
    form16_filename: str | None = None
    ais_filename: str | None = None


def _apply_ais_prepaid(filing: TaxFiling, documents: list[dict]) -> None:
    """Populate advance / self-assessment tax from an uploaded AIS document.

    AIS extraction may be a dict with an ``ais_data`` key, a list containing
    such a dict, or a flat dict.
    """
    for doc in documents:
        if doc.get("doc_type") != "ais":
            continue
        ais_json = doc.get("extraction_json", {})
        ais_data = None
        if isinstance(ais_json, list) and ais_json:
            ais_data = ais_json[0].get("ais_data", ais_json[0])
        elif isinstance(ais_json, dict):
            ais_data = ais_json.get("ais_data", ais_json)
        if ais_data:
            if ais_data.get("advance_tax_paid", 0) > 0:
                filing.advance_tax_paid = float(ais_data["advance_tax_paid"])
            if ais_data.get("self_assessment_tax_paid", 0) > 0:
                filing.self_assessment_tax_paid = float(ais_data["self_assessment_tax_paid"])
        break


def compute_filing(
    user_id: int,
    assessment_year: str,
    mode: Mode = "preview",
) -> ComputeResult:
    """Assemble → reconcile → compute both regimes → determine ITR form, persist.

    The single computation entrypoint both surfaces use. ``mode`` flows to the
    confirmed-data gate: ``"preview"`` (live comparison) or ``"final"`` (requires
    every non-zero + personal section confirmed; raises ``UnconfirmedDataError``).

    Raises ``FilingNotFound`` if there is no filing to compute.
    """
    filing = get_tax_filing(user_id, assessment_year)
    if filing is None:
        raise FilingNotFound(assessment_year)

    documents = list_tax_documents(user_id, assessment_year)

    # Assemble from parsed documents (best-effort; existing filing is passed as
    # `base` so manual edits are preserved when no docs override a field).
    try:
        from finagent.tax.io import assemble
        filing = assemble(user_id, parsed_documents=documents, base=filing)
    except (ImportError, NotImplementedError):
        pass
    except Exception as exc:  # pragma: no cover - defensive
        log.warning("assemble failed, using existing filing: %s", exc)

    _apply_ais_prepaid(filing, documents)

    issues = reconcile(filing)
    filing.validation_warnings = [i.message for i in issues if i.severity.value == "warning"]
    filing.validation_errors = [i.message for i in issues if i.severity.value == "error"]

    filing = compare_regimes(filing, mode=mode)
    filing.determine_itr_form()
    filing.status = "computed"
    save_tax_filing(filing)

    try:
        reason = get_recommendation_reason(filing)
    except Exception:
        reason = ""

    return ComputeResult(filing=filing, issues=issues, reason=reason)


def generate_itr(user_id: int, assessment_year: str) -> GenerateResult:
    """Gate → recompute on confirmed data → validate → build ITR JSON → persist.

    The single ITR-export entrypoint both surfaces use. Raises:
    - ``FilingNotFound`` — no filing
    - ``NotComputed`` — compute hasn't run (status not computed/validated/exported)
    - ``UnconfirmedSections`` — income or personal-info sections unconfirmed
    - ``ValidationFailed`` — blocking validation errors
    - ``ITRBuildError`` — builder failed
    """
    from finagent.tax.validate import validate_filing, validate_itr_json, validate_cbdt_rules
    from finagent.tax.output import build_itr1_json, build_itr2_json

    filing = get_tax_filing(user_id, assessment_year)
    if filing is None:
        raise FilingNotFound(assessment_year)
    if filing.status not in ("computed", "validated", "exported"):
        raise NotComputed(filing.status)

    # Confirmed-data gate: income + personal-info sections must all be confirmed.
    unconfirmed = filing.get_unconfirmed_sections() + filing.get_unconfirmed_personal_sections()
    if unconfirmed:
        raise UnconfirmedSections(unconfirmed)

    # Filed numbers must derive from the confirmed working layer (final mode).
    filing = compare_regimes(filing, mode="final")

    # Layer 1 — filing-level validation (personal info, income sanity, eligibility).
    result = validate_filing(filing)
    if not result.is_valid:
        raise ValidationFailed(result)
    # `result` now carries filing-level warnings only; layers 2 & 3 merge in.

    if filing.itr_form is None:
        filing.determine_itr_form()
    itr_form = filing.itr_form.value
    try:
        itr_json = (
            build_itr1_json(filing) if itr_form == "ITR-1" else build_itr2_json(filing)
        )
    except (ImportError, NotImplementedError):
        itr_json = {
            "status": "builder_not_implemented",
            "message": f"{itr_form} builder unavailable.",
            "assessment_year": assessment_year,
            "itr_form": itr_form,
        }
    except Exception as exc:  # pragma: no cover - defensive
        raise ITRBuildError(itr_form, str(exc))

    # Layers 2 & 3 — CBDT JSON-schema + e-filing business rules on the built JSON
    # (skipped for the not-implemented placeholder). The filed JSON must pass the
    # same checks the portal applies.
    if itr_json.get("status") != "builder_not_implemented":
        result = result.merge(validate_itr_json(itr_json, itr_form))
        result = result.merge(validate_cbdt_rules(itr_json, itr_form))
        if not result.is_valid:
            filing.validation_errors = result.error_messages()[:20]
            filing.validation_warnings = result.warning_messages()[:10]
            save_tax_filing(filing)
            raise SchemaInvalid(itr_form, result)

    filing.itr_json = itr_json
    filing.status = "exported"
    filing.validation_warnings = result.warning_messages()[:10]
    save_tax_filing(filing)

    return GenerateResult(
        itr_form=itr_form,
        itr_json=itr_json,
        warnings=result.warning_messages(),
        download_path=f"/tax/itr-json/{assessment_year}",
    )


def start_filing(user_id: int, assessment_year: str = "2026-27") -> TaxFiling:
    """Return the existing filing or create a fresh draft (idempotent)."""
    filing = get_tax_filing(user_id, assessment_year)
    if filing is None:
        filing = TaxFiling(user_id=user_id, assessment_year=assessment_year, status="draft")
        save_tax_filing(filing)
    return filing


def update_field(user_id: int, assessment_year: str, section: str, field: str, value: float) -> TaxFiling:
    """Set one editable working-layer field (validated), then unconfirm its section.

    Validation (section + field belong to the schema, value coercible) is done by
    the ``FieldUpdate`` contract. Raises ``FilingNotFound`` / ``ValueError``.
    """
    from finagent.tax.contracts import FieldUpdate

    upd = FieldUpdate(section=section, field=field, value=value)  # validates at the boundary
    filing = get_tax_filing(user_id, assessment_year)
    if filing is None:
        raise FilingNotFound(assessment_year)

    spec = SECTION_FIELD_MAP[upd.section]
    if spec.get("type") == "property_list":
        raise ValueError("house-property fields are edited via /tax/house-property, not update_field")
    if spec["model_path"] is None:
        setattr(filing, upd.field, upd.value)          # top-level (tds)
    else:
        setattr(getattr(filing, spec["model_path"]), upd.field, upd.value)

    filing.unconfirm_section(upd.section)
    save_tax_filing(filing)
    return filing


def confirm_section(user_id: int, assessment_year: str, confirm_input) -> TaxFiling:
    """Record a section's verification. ``confirm_input`` is a validated SectionConfirmInput.

    Enforces coverage: every non-zero field in the section must have a judgement.
    Raises ``FilingNotFound`` / ``ValidationFailed``.
    """
    from datetime import datetime, timezone
    from finagent.models.tax import (
        FieldJudgement,
        SectionConfirmation,
        get_non_zero_fields_for_section,
    )

    filing = get_tax_filing(user_id, assessment_year)
    if filing is None:
        raise FilingNotFound(assessment_year)

    required = get_non_zero_fields_for_section(filing, confirm_input.section)
    judged = {j.field for j in confirm_input.judgements}
    missing = [f for f in required if f not in judged]
    if missing:
        result = ValidationResult.from_strings(
            [f"Missing judgements for non-zero field(s): {', '.join(missing)}"],
            [],
            source="filing",
        )
        raise ValidationFailed(result)

    filing.section_confirmations[confirm_input.section] = SectionConfirmation(
        section=confirm_input.section,
        confirmed_at=datetime.now(timezone.utc).isoformat(),
        judgements=[
            FieldJudgement(field=j.field, verdict=j.verdict, source=j.source, note=j.note)
            for j in confirm_input.judgements
        ],
        summary=confirm_input.summary,
    )
    save_tax_filing(filing)
    return filing


def set_preferred_regime(user_id: int, assessment_year: str, regime: "TaxRegime | None") -> TaxFiling:
    """Set or clear the user's explicit regime override.

    When regime is None the system auto-picks the lower-tax regime on next compute.
    Unconfirms no sections — regime choice alone doesn't invalidate verified income data.
    Raises ``FilingNotFound``.
    """
    filing = get_tax_filing(user_id, assessment_year)
    if filing is None:
        raise FilingNotFound(assessment_year)
    filing.preferred_regime = regime
    # If a preference is set, seed recommended_regime immediately so the UI
    # reflects the choice before the next compute run.
    if regime is not None:
        filing.recommended_regime = regime
    save_tax_filing(filing)
    return filing


def clear_filing(user_id: int, assessment_year: str) -> None:
    """Soft-delete the filing and shelve all uploaded documents.

    Filing record: soft-deleted (deleted_at set) — preserved for audit.
    Document records: shelved (shelved_at set) — excluded from active queries
    but retained in DB for audit/recovery.
    Physical files: moved from uploads/ to uploads/_archive/{user_id}/{ay}/
    so they can be recovered if needed.

    Raises ``FilingNotFound`` if no active filing exists.
    """
    import shutil
    from datetime import datetime, timezone
    from pathlib import Path
    from finagent.storage.tax_ops import soft_delete_tax_filing, shelve_tax_documents

    deleted = soft_delete_tax_filing(user_id, assessment_year)
    if not deleted:
        raise FilingNotFound(assessment_year)

    # Shelve document records — get back list of shelved docs for file move
    shelved_docs = shelve_tax_documents(user_id, assessment_year)

    # Move physical files to archive
    try:
        repo_root = Path(__file__).resolve().parents[3]
        uploads_root = repo_root / "agent" / "arth" / "uploads"
        user_upload_dir = uploads_root / str(user_id)

        if user_upload_dir.exists():
            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
            archive_dir = uploads_root / "_archive" / str(user_id) / f"{assessment_year}_{ts}"
            archive_dir.mkdir(parents=True, exist_ok=True)
            # Move contents (not the dir itself, preserving structure)
            for item in user_upload_dir.iterdir():
                shutil.move(str(item), str(archive_dir / item.name))
            log.info("clear_filing: archived %d file(s) to %s", len(list(archive_dir.iterdir())), archive_dir)
    except Exception as exc:
        log.warning("clear_filing: file archive failed (non-fatal): %s", exc)

    log.info(
        "clear_filing: user=%d AY=%s — filing soft-deleted, %d doc(s) shelved",
        user_id, assessment_year, len(shelved_docs),
    )


def quick_confirm_section(user_id: int, assessment_year: str, section: str) -> TaxFiling:
    """Manually confirm a section from the UI without agent verification.

    Auto-generates ``user_confirmed`` judgements for every non-zero field.
    Used as a fallback when the agent times out or fails to call tax_confirm_section.
    Raises ``FilingNotFound`` / ``ValueError`` (invalid section).
    """
    from finagent.models.tax import (
        CONFIRMABLE_SECTIONS,
        get_non_zero_fields_for_section,
    )
    from finagent.tax.contracts import SectionConfirmInput

    if section not in CONFIRMABLE_SECTIONS:
        raise ValueError(f"Unknown section '{section}'. Must be one of: {', '.join(CONFIRMABLE_SECTIONS)}")

    filing = get_tax_filing(user_id, assessment_year)
    if filing is None:
        raise FilingNotFound(assessment_year)

    required_fields = get_non_zero_fields_for_section(filing, section)
    auto_judgements = [
        {"field": f, "verdict": "user_confirmed", "source": "user_verbal",
         "note": "Manually confirmed via UI (agent verification bypassed)"}
        for f in required_fields
    ]
    confirm_input = SectionConfirmInput(
        section=section,
        judgements=auto_judgements,
        summary=f"Manually confirmed by user via UI — all {len(required_fields)} field(s) marked as user-verified.",
    )
    return confirm_section(user_id, assessment_year, confirm_input)


def get_source_data(user_id: int, assessment_year: str) -> SourceData:
    """Return the raw read-only SOURCE extractions (most-recent form16 + ais, all others).

    These are immutable parsed documents — the agent reads them to reconcile,
    never the reconciled filing. Used by both MCP `tax_get_source_data` and REST
    `/tax/source-data`.
    """
    documents = list_tax_documents(user_id, assessment_year)
    sd = SourceData()
    for doc in sorted(documents, key=lambda d: d.get("uploaded_at", ""), reverse=True):
        if doc["doc_type"] == "form16" and sd.form16 is None:
            sd.form16 = doc.get("extraction_json")
            sd.form16_filename = doc.get("filename")
        elif doc["doc_type"] == "ais" and sd.ais is None:
            sd.ais = doc.get("extraction_json")
            sd.ais_filename = doc.get("filename")
        elif doc["doc_type"] == "other":
            sd.other.append({
                "id": doc["id"],
                "filename": doc["filename"],
                "uploaded_at": doc.get("uploaded_at"),
                "parsed": doc.get("extraction_json"),
            })
    return sd


__all__ = [
    "start_filing",
    "update_field",
    "confirm_section",
    "quick_confirm_section",
    "set_preferred_regime",
    "clear_filing",
    "compute_filing",
    "generate_itr",
    "get_source_data",
    "ComputeResult",
    "GenerateResult",
    "SourceData",
    "FilingNotFound",
    "NotComputed",
    "UnconfirmedSections",
    "ValidationFailed",
    "ITRBuildError",
    "SchemaInvalid",
]
