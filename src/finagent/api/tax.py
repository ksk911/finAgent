"""Tax filing API endpoints — upload, summarize, compute, export."""
import dataclasses
import logging
import shutil
import tempfile
import traceback
from enum import Enum
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from finagent.api.deps import require_auth
from finagent.connectors.base import ConnectorRegistry
from finagent.connectors.form16 import Form16Connector
from finagent.connectors.bank_interest import BankInterestConnector
from finagent.connectors.ais import AISConnector
from finagent.models.tax import TaxFiling, OtherIncome, CapitalGains, PersonalInfo
from finagent.storage.tax_ops import (
    get_tax_filing,
    list_tax_documents,
    save_tax_document,
    save_tax_filing,
    update_filing_status,
)
from finagent.tax.regime_optimizer import compare_regimes, get_recommendation_reason

log = logging.getLogger("finagent.api.tax")
router = APIRouter(tags=["tax"])

# Tax-specific connector registry
_tax_registry = ConnectorRegistry()
_tax_registry.register(Form16Connector())
_tax_registry.register(BankInterestConnector())
_tax_registry.register(AISConnector())


def _serialize(obj: Any) -> Any:
    """Recursively serialize Pydantic models / dataclasses / enums to JSON-safe dicts."""
    from pydantic import BaseModel
    if obj is None:
        return None
    if isinstance(obj, BaseModel):
        return obj.model_dump(mode="json")
    if isinstance(obj, Enum):
        return obj.value
    if dataclasses.is_dataclass(obj):
        result = {}
        for f in dataclasses.fields(obj):
            result[f.name] = _serialize(getattr(obj, f.name))
        return result
    if isinstance(obj, list):
        return [_serialize(item) for item in obj]
    if isinstance(obj, dict):
        return {k: _serialize(v) for k, v in obj.items()}
    return obj


# Field → section mapping for manual-input override tracking.
# Core fields derived from SECTION_FIELD_MAP (can't drift).
# Aliases added explicitly for endpoint field names that differ from model names.
def _build_field_to_section() -> dict[str, str]:
    from finagent.models.tax import SECTION_FIELD_MAP
    mapping: dict[str, str] = {}
    for section, spec in SECTION_FIELD_MAP.items():
        for field in spec.get("fields", []):
            mapping[field] = section
    # Aliases: endpoint field names that differ from model field names
    aliases = {
        # Salary extras
        "employer_name": "salary", "employer_tan": "salary",
        "entertainment_allowance": "salary",
        # TDS
        "tds_deposited": "tds",
        # Dividends (endpoint uses "dividend_income", model has "total")
        "dividend_income": "dividends",
        # Crypto (endpoint uses crypto_sale/cost, model has sale_value/cost_of_acquisition)
        "crypto_sale": "crypto", "crypto_cost": "crypto",
        # Freelance (endpoint uses freelance_receipts/expenses, model has gross_receipts/expenses)
        "freelance_receipts": "freelance", "freelance_expenses": "freelance",
        # Winnings (endpoint uses "winnings", model has "total")
        "winnings": "winnings",
        # Other income
        "other_sources": "other",
        # Capital gains extras not in SECTION_FIELD_MAP.fields
        "rsu_is_ltcg": "capgains", "property_improvement": "capgains",
        "property_year": "capgains", "property_stcg": "capgains",
        "property_ltcg": "capgains", "gold_year": "capgains",
        # Deduction aliases
        "employer_nps": "deductions", "rent_80gg": "deductions",
        "rent_80gg_months": "deductions",
    }
    # House property (all hp_* prefixed fields)
    for prefix in ("hp_self_", "hp_rent_"):
        for suffix in ("address", "interest", "coowner", "coowner_pan", "share",
                       "precon_interest", "lender", "lender_pan", "loan_date",
                       "annual", "tenant", "tenant_pan", "municipal"):
            aliases[prefix + suffix] = "house"
    # Foreign assets (nested object key)
    aliases["foreign_assets"] = "foreign_assets"
    mapping.update(aliases)
    return mapping

_FIELD_TO_SECTION: dict[str, str] = _build_field_to_section()


def _mark_manual_input_overridden(filing: "TaxFiling", request_body: dict) -> None:
    """Mark sections as user-overridden based on which fields were updated."""
    sections_touched: set[str] = set()
    for field in request_body:
        section = _FIELD_TO_SECTION.get(field)
        if section:
            sections_touched.add(section)
    for section in sections_touched:
        if section not in filing.user_overridden_sections:
            filing.user_overridden_sections.append(section)


@router.post("/tax/upload")
async def tax_upload(
    user_id: int = Depends(require_auth),
    files: list[UploadFile] = File(...),
    password: str = Form(""),
    assessment_year: str = Form("2026-27"),
    doc_type: str = Form(""),  # Optional: form16, ais, bank_interest. Empty = auto-detect.
):
    """Upload tax document(s), auto-detect type, parse, and persist extraction."""
    results = []

    for file in files:
        # Preserve original file extension for connector detection
        ext = Path(file.filename or "unknown.pdf").suffix or ".pdf"
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            content = await file.read()
            tmp.write(content)
            tmp_path = Path(tmp.name)

        try:
            domain, parsed_objects = _parse_with_hint(tmp_path, password, doc_type)
            doc_type = _detect_doc_type(parsed_objects)
            extraction_result = _serialize(parsed_objects)
            confidence = _extract_confidence(parsed_objects)

            doc_id = save_tax_document(
                user_id=user_id,
                ay=assessment_year,
                filename=file.filename or "unknown.pdf",
                doc_type=doc_type,
                extraction_result=extraction_result,
                confidence=confidence,
            )

            # Ensure a draft filing exists for this AY
            _ensure_filing_exists(user_id, assessment_year)
            update_filing_status(user_id, assessment_year, "documents_parsed")

            # For Form 16, immediately update the filing with extracted salary/deductions
            if doc_type == "form16" and parsed_objects:
                _apply_form16_to_filing(user_id, assessment_year, parsed_objects)

            # For AIS, store parsed data on the filing for reconciler
            if doc_type == "ais" and parsed_objects:
                _apply_ais_to_filing(user_id, assessment_year, parsed_objects)

            results.append({
                "filename": file.filename,
                "doc_type": doc_type,
                "domain": domain,
                "confidence": confidence,
                "doc_id": doc_id,
                "items_extracted": len(parsed_objects),
            })
        except ValueError as e:
            results.append({
                "filename": file.filename,
                "error": str(e),
            })
        except Exception as e:
            log.error(f"Upload failed for {file.filename}: {e}\n{traceback.format_exc()}")
            results.append({
                "filename": file.filename,
                "error": f"Processing failed: {str(e)}",
            })
        finally:
            tmp_path.unlink(missing_ok=True)

    return JSONResponse({"status": "ok", "results": results})


def _save_raw_file(user_id: int, src: Path, filename: str) -> Path:
    """Save a raw uploaded file that the generic parser couldn't handle.

    The agent can access these via its read tool (scoped to __AGENT_DIR__/**)
    and use the pdf/xlsx skills with shell tools for manual extraction.
    """
    # __file__ = src/finagent/api/tax.py → repo_root = ../../../
    repo_root = Path(__file__).resolve().parent.parent.parent.parent
    uploads_root = repo_root / "agent" / "arth" / "uploads"
    user_dir = uploads_root / str(user_id) / "raw"
    user_dir.mkdir(parents=True, exist_ok=True)

    # Prefix with timestamp to avoid collisions
    from datetime import datetime
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = user_dir / f"{ts}_{filename}"
    import shutil
    shutil.copy2(src, dest)
    log.info(f"Saved raw file for manual agent extraction: {dest}")
    return dest


@router.post("/tax/upload-other")
async def tax_upload_other(
    user_id: int = Depends(require_auth),
    files: list[UploadFile] = File(...),
    password: str = Form(""),
    assessment_year: str = Form("2026-27"),
):
    """Upload generic documents (PDF/XLSX/CSV), parse to JSON, and store for agent use.

    Unlike /tax/upload (which uses tax-specific connectors), this uses the
    generic_document parser to extract raw text/tables/data without domain
    knowledge. The JSON result is stored as a tax document with doc_type='other'
    so the agent can read it via tools.
    """
    from finagent.connectors.generic_document import parse_document

    results = []

    for file in files:
        ext = Path(file.filename or "upload.pdf").suffix or ".pdf"
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            content = await file.read()
            tmp.write(content)
            tmp_path = Path(tmp.name)

        try:
            pwd = password.strip() if password else None
            parsed = parse_document(tmp_path, password=pwd)

            if "error" in parsed:
                # Parser failed — save raw file for agent to handle manually
                saved_path = _save_raw_file(user_id, tmp_path, file.filename or "unknown")
                doc_id = save_tax_document(
                    user_id=user_id,
                    ay=assessment_year,
                    filename=file.filename or "unknown",
                    doc_type="other_failed",
                    extraction_result={
                        "error": parsed["error"],
                        "file_path": str(saved_path),
                        "instruction": (
                            "Generic parser could not extract this file. "
                            "Use the 'pdf' skill (for PDFs) or 'xlsx' skill (for spreadsheets) "
                            f"to extract data from: {saved_path}. "
                            "You have shell access with pdftotext, qpdf, python3, etc."
                        ),
                    },
                    confidence=0.0,
                )
                _ensure_filing_exists(user_id, assessment_year)
                results.append({
                    "filename": file.filename,
                    "error": parsed["error"],
                    "doc_id": doc_id,
                    "fallback": True,
                    "file_path": str(saved_path),
                })
                continue

            doc_id = save_tax_document(
                user_id=user_id,
                ay=assessment_year,
                filename=file.filename or "unknown",
                doc_type="other",
                extraction_result=parsed,
                confidence=0.8,
            )

            _ensure_filing_exists(user_id, assessment_year)

            results.append({
                "filename": file.filename,
                "doc_type": parsed.get("type", "other"),
                "doc_id": doc_id,
                "pages": parsed.get("pages"),
                "sheets": list(parsed.get("sheets", {}).keys()) if parsed.get("sheets") else None,
                "size_chars": len(str(parsed)),
            })
        except Exception as e:
            log.error(f"Generic document parse failed for {file.filename}: {e}\n{traceback.format_exc()}")
            results.append({"filename": file.filename, "error": f"Parsing failed: {str(e)}"})
        finally:
            tmp_path.unlink(missing_ok=True)

    return JSONResponse({"status": "ok", "results": results})


@router.get("/tax/source-data/{ay}")
async def tax_source_data(ay: str, user_id: int = Depends(require_auth)):
    """Return raw parsed data from all uploaded documents.

    Returns the extraction_json from the most recent form16, ais, and
    all 'other' (PDF/XLSX/CSV) documents. These are immutable source-of-truth
    documents — not the reconciled final data. The agent reads these to
    extract income, deductions, and capital gains for tax computation.
    """
    from finagent.tax import service
    sd = service.get_source_data(user_id, ay)
    return JSONResponse({
        "status": "ok",
        "form16": sd.form16,
        "ais": sd.ais,
        "other": sd.other,
    })


@router.get("/tax/summary/{ay}")
async def tax_summary(ay: str, user_id: int = Depends(require_auth)):
    """Return current TaxFiling summary for an assessment year."""
    filing = get_tax_filing(user_id, ay)
    if filing is None:
        raise HTTPException(status_code=404, detail=f"No tax filing found for AY {ay}")

    summary = {
        "assessment_year": filing.assessment_year,
        "financial_year": filing.financial_year,
        "itr_form": filing.itr_form.value if filing.itr_form else None,
        "status": filing.status,
        "confirmed_sections": list(filing.section_confirmations.keys()),
        "income": {
            "salary": _serialize(filing.salary),
            "capital_gains": _serialize(filing.capital_gains),
            "interest_income": _serialize(filing.interest_income),
            "dividend_income": _serialize(filing.dividend_income),
            "winnings_income": _serialize(filing.winnings_income),
            "crypto_income": _serialize(filing.crypto_income),
            "freelance_income": _serialize(filing.freelance_income),
            "house_property": _serialize(filing.house_property),
            "other_income": _serialize(filing.other_income),
            "foreign_assets": _serialize(filing.foreign_assets),
        },
        "deductions": _serialize(filing.deductions),
        "computation": {
            "old_regime": _serialize(filing.old_regime),
            "new_regime": _serialize(filing.new_regime),
            "preferred_regime": filing.preferred_regime.value if filing.preferred_regime else None,
            "recommended_regime": filing.recommended_regime.value if filing.recommended_regime else None,
            "savings_from_recommendation": filing.savings_from_recommendation,
            "recommendation_reason": _get_recommendation_reason_safe(filing),
        },
        "validation_errors": filing.validation_errors,
        "validation_warnings": filing.validation_warnings,
        "advance_tax_paid": filing.advance_tax_paid,
        "self_assessment_tax_paid": filing.self_assessment_tax_paid,
    }

    return JSONResponse({"status": "ok", "summary": summary})


@router.get("/tax/documents/{ay}")
async def tax_documents(ay: str, user_id: int = Depends(require_auth)):
    """List uploaded documents with status for an assessment year."""
    documents = list_tax_documents(user_id, ay)
    return JSONResponse({"status": "ok", "documents": documents})


@router.post("/tax/compute/{ay}")
async def tax_compute(ay: str, user_id: int = Depends(require_auth)):
    """Run assembler + reconciler + regime optimizer. Return comparison.

    Thin adapter over the shared service (the SAME core the MCP tax_compute tool
    uses) — preview mode for the live comparison.
    """
    from finagent.tax import service
    try:
        result = service.compute_filing(user_id, ay, mode="preview")
    except service.FilingNotFound:
        raise HTTPException(status_code=404, detail=f"No tax filing found for AY {ay}")
    except Exception as e:
        log.error(f"Tax computation failed: {e}\n{traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=f"Tax computation failed: {str(e)}")

    filing = result.filing
    reason = result.reason

    comparison = {
        "old_regime": _serialize(filing.old_regime),
        "new_regime": _serialize(filing.new_regime),
        "recommended_regime": filing.recommended_regime.value if filing.recommended_regime else None,
        "savings_from_recommendation": filing.savings_from_recommendation,
        "recommendation_reason": reason,
        "itr_form": filing.itr_form.value if filing.itr_form else None,
        "validation_errors": filing.validation_errors,
        "validation_warnings": filing.validation_warnings,
    }

    return JSONResponse({"status": "ok", "comparison": comparison})


@router.get("/tax/itr-json/{ay}")
async def tax_itr_json(ay: str, user_id: int = Depends(require_auth)):
    """Download ITR JSON. Generates on-demand if filing is computed but JSON not yet built."""
    # Generate via the shared service — the SAME gate→recompute→validate→build
    # core the MCP tax_generate_itr tool uses (P5b). Domain exceptions → HTTP.
    from finagent.tax import service
    try:
        result = service.generate_itr(user_id, ay)
    except service.FilingNotFound:
        raise HTTPException(status_code=404, detail=f"No tax filing found for AY {ay}")
    except service.NotComputed as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Filing status is '{exc.status}'. Run /tax/compute first before exporting.",
        )
    except service.UnconfirmedSections as exc:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Cannot export ITR JSON — sections not yet verified",
                "unconfirmed_sections": exc.sections,
                "hint": "Verify income/deduction sections (Verify with Arth) and personal "
                        "info (identity, address, bank) before downloading.",
            },
        )
    except service.ValidationFailed as exc:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Cannot export ITR JSON — validation errors exist",
                "errors": exc.errors,
                "issues": [i.model_dump() for i in exc.result.errors],
            },
        )
    except service.ITRBuildError as exc:
        log.error("ITR builder failed: %s", exc.detail)
        raise HTTPException(status_code=500, detail=str(exc))
    except service.SchemaInvalid as exc:
        # Suraj's CBDT schema / business-rule layers (now run inside the service)
        log.error("ITR_SCHEMA_FAILURE user=%s ay=%s form=%s count=%d first=%s",
                  user_id, ay, exc.itr_form, len(exc.errors), (exc.errors[0][:150] if exc.errors else ""))
        raise HTTPException(
            status_code=500,
            detail={
                "message": f"Generated {exc.itr_form} JSON fails portal validation — cannot be uploaded",
                "errors": exc.errors[:20],
                "warnings": exc.warnings[:10],
                "issues": [i.model_dump() for i in exc.result.errors[:20]],
                "hint": "This is a system issue, not something you did wrong. Our team has been notified.",
            },
        )

    return JSONResponse(
        content=result.itr_json,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="ITR_{ay}.json"'},
    )


@router.get("/tax/verification-report/{ay}")
async def tax_verification_report(ay: str, user_id: int = Depends(require_auth)):
    """Return structured verification data for client-side PDF generation."""
    from finagent.models.tax import get_non_zero_fields_for_section, SECTION_FIELD_MAP

    filing = get_tax_filing(user_id, ay)
    if filing is None:
        raise HTTPException(status_code=404, detail=f"No tax filing found for AY {ay}")

    if not filing.section_confirmations:
        raise HTTPException(
            status_code=400,
            detail="No sections have been verified yet. Ask Arth to verify your income and deduction sections first.",
        )

    # Helper to get field value from the filing
    def _get_field_value(section_id: str, field_name: str):
        spec = SECTION_FIELD_MAP.get(section_id)
        if not spec:
            return None
        if spec.get("type") == "property_list":
            # For house property, aggregate across entries
            hp = filing.house_property
            # Strip trailing _0, _1 etc. from field name
            base_field = field_name.rsplit("_", 1)[0] if field_name[-1].isdigit() and "_" in field_name else field_name
            total = 0
            for prop in hp.properties:
                val = getattr(prop, base_field, 0)
                if isinstance(val, (int, float)):
                    total += val
            return total if total else None
        elif spec["model_path"] is None:
            # Top-level fields (tds)
            val = getattr(filing, field_name, None)
            if val is not None:
                return val
            # Fuzzy: try all fields in spec
            for f in spec["fields"]:
                if f.replace("_", "") == field_name.replace("_", ""):
                    return getattr(filing, f, None)
            return None
        else:
            obj = getattr(filing, spec["model_path"], None)
            if obj is None:
                return None
            # Exact match first
            val = getattr(obj, field_name, None)
            if val is not None:
                return val
            # Fuzzy: try all fields in the spec
            for f in spec["fields"]:
                if f.replace("_", "") == field_name.replace("_", ""):
                    return getattr(obj, f, None)
            # Last resort: if section has only one field, return it
            if len(spec["fields"]) == 1:
                return getattr(obj, spec["fields"][0], None)
            return None

    # Build structured report data
    sections = []
    for section_id in filing.get_non_zero_sections():
        confirmation = filing.section_confirmations.get(section_id)
        if confirmation:
            judgements_with_values = []
            for j in confirmation.judgements:
                value = _get_field_value(section_id, j.field)
                judgements_with_values.append({
                    "field": j.field,
                    "value": value,
                    "verdict": j.verdict,
                    "source": j.source,
                    "note": j.note,
                })
            sections.append({
                "section": section_id,
                "status": "verified",
                "confirmed_at": confirmation.confirmed_at,
                "summary": confirmation.summary,
                "judgements": judgements_with_values,
            })
        else:
            sections.append({
                "section": section_id,
                "status": "unverified",
                "confirmed_at": None,
                "summary": None,
                "judgements": [],
            })

    # Count flagged items
    flagged_count = sum(
        1 for s in sections
        for j in s["judgements"] if j["verdict"] == "flagged"
    )

    report = {
        "filing": {
            "name": filing.personal_info.name,
            "pan": filing.personal_info.pan,
            "assessment_year": filing.assessment_year,
            "financial_year": filing.financial_year,
            "regime": filing.recommended_regime.value if filing.recommended_regime else None,
            "itr_form": filing.itr_form.value if filing.itr_form else None,
        },
        "summary": {
            "total_sections": len(filing.get_non_zero_sections()),
            "verified_count": len(filing.section_confirmations),
            "flagged_count": flagged_count,
        },
        "sections": sections,
    }

    return JSONResponse(content=report)


@router.post("/tax/manual-input/{ay}")
async def tax_manual_input(ay: str, request_body: dict, user_id: int = Depends(require_auth)):
    """Accept manually entered data (interest, rent, CG amounts)."""
    filing = get_tax_filing(user_id, ay)
    if filing is None:
        # Create a new filing if one doesn't exist
        filing = TaxFiling(user_id=user_id, assessment_year=ay)

    # Map input fields to filing model
    # Salary fields (from Form 16 editable inputs)
    if "employer_name" in request_body:
        filing.salary.employer_name = str(request_body["employer_name"])
    if "employer_tan" in request_body:
        filing.salary.employer_tan = str(request_body["employer_tan"])
    if "employer_address" in request_body:
        filing.salary.employer_address = str(request_body["employer_address"])
    if "employer_city" in request_body:
        filing.salary.employer_city = str(request_body["employer_city"])
    if "employer_state" in request_body:
        filing.salary.employer_state = str(request_body["employer_state"])
    if "employer_pin_code" in request_body:
        filing.salary.employer_pin_code = str(request_body["employer_pin_code"])
    if "gross_salary" in request_body:
        filing.salary.gross_salary = float(request_body["gross_salary"])
    if "perquisites" in request_body:
        filing.salary.perquisites = float(request_body["perquisites"])
    if "profits_in_lieu" in request_body:
        filing.salary.profits_in_lieu = float(request_body["profits_in_lieu"])
    if "hra_exemption" in request_body:
        filing.salary.hra_exemption = float(request_body["hra_exemption"])
    if "lta_exemption" in request_body:
        filing.salary.lta_exemption = float(request_body["lta_exemption"])
    if "other_exemptions" in request_body:
        filing.salary.other_exemptions = float(request_body["other_exemptions"])
    if "standard_deduction" in request_body:
        filing.salary.standard_deduction = float(request_body["standard_deduction"])
    if "professional_tax" in request_body:
        filing.salary.professional_tax = float(request_body["professional_tax"])
    if "entertainment_allowance" in request_body:
        filing.salary.entertainment_allowance = float(request_body["entertainment_allowance"])
    if "tds_deducted" in request_body:
        filing.salary.tds_deducted = float(request_body["tds_deducted"])
    if "tds_deposited" in request_body:
        filing.salary.tds_deposited = float(request_body["tds_deposited"])
        filing.tds_salary = float(request_body["tds_deposited"])
    if "tds_non_salary" in request_body:
        filing.tds_non_salary = float(request_body["tds_non_salary"])
    if "tcs" in request_body:
        filing.tcs = float(request_body["tcs"])

    # Interest income fields
    if "savings_interest" in request_body:
        filing.interest_income.savings_interest = float(request_body["savings_interest"])
    if "po_savings_interest" in request_body:
        filing.interest_income.po_savings_interest = float(request_body["po_savings_interest"])
    if "fd_interest" in request_body:
        filing.interest_income.fd_interest = float(request_body["fd_interest"])
    if "rd_interest" in request_body:
        filing.interest_income.rd_interest = float(request_body["rd_interest"])
    if "p2p_interest" in request_body:
        filing.interest_income.p2p_interest = float(request_body["p2p_interest"])
    if "bond_interest" in request_body:
        filing.interest_income.bond_interest = float(request_body["bond_interest"])
    if "epf_interest" in request_body:
        filing.interest_income.epf_interest = float(request_body["epf_interest"])
    if "refund_interest" in request_body:
        filing.interest_income.refund_interest = float(request_body["refund_interest"])
    if "other_interest" in request_body:
        filing.interest_income.other_interest = float(request_body["other_interest"])
    if "dividend_income" in request_body:
        filing.dividend_income.total = float(request_body["dividend_income"])
    if "crypto_sale" in request_body:
        filing.crypto_income.sale_value = float(request_body["crypto_sale"])
    if "crypto_cost" in request_body:
        filing.crypto_income.cost_of_acquisition = float(request_body["crypto_cost"])
    if "freelance_receipts" in request_body:
        filing.freelance_income.gross_receipts = float(request_body["freelance_receipts"])
    if "freelance_expenses" in request_body:
        filing.freelance_income.expenses = float(request_body["freelance_expenses"])
    if "winnings" in request_body:
        filing.winnings_income.total = float(request_body["winnings"])
    if "other_sources" in request_body:
        filing.other_income.other_sources = float(request_body["other_sources"])

    # House property fields — adds/updates entries in the properties list
    if "hp_self_address" in request_body or "hp_self_interest" in request_body:
        # Find or create the first self-occupied entry
        from finagent.models.tax import HousePropertyEntry
        self_props = [p for p in filing.house_property.properties if p.property_type == "self_occupied"]
        if not self_props:
            entry = HousePropertyEntry(property_type="self_occupied")
            filing.house_property.properties.append(entry)
        else:
            entry = self_props[0]
        if "hp_self_address" in request_body:
            entry.address = str(request_body["hp_self_address"])
        if "hp_self_coowner" in request_body:
            entry.coowner = str(request_body["hp_self_coowner"])
        if "hp_self_coowner_pan" in request_body:
            entry.coowner_pan = str(request_body["hp_self_coowner_pan"])
        if "hp_self_share" in request_body:
            entry.ownership_pct = float(request_body["hp_self_share"])
        if "hp_self_interest" in request_body:
            entry.loan_interest = float(request_body["hp_self_interest"])
        if "hp_self_precon_interest" in request_body:
            entry.pre_construction_interest = float(request_body["hp_self_precon_interest"])
        if "hp_self_lender" in request_body:
            entry.lender_name = str(request_body["hp_self_lender"])
        if "hp_self_lender_pan" in request_body:
            entry.lender_pan = str(request_body["hp_self_lender_pan"])
        if "hp_self_loan_date" in request_body:
            entry.loan_date = str(request_body["hp_self_loan_date"])

    if "hp_rent_address" in request_body or "hp_rent_annual" in request_body:
        # Find or create the first let-out entry
        from finagent.models.tax import HousePropertyEntry
        rent_props = [p for p in filing.house_property.properties if p.property_type == "let_out"]
        if not rent_props:
            entry = HousePropertyEntry(property_type="let_out")
            filing.house_property.properties.append(entry)
        else:
            entry = rent_props[0]
        if "hp_rent_address" in request_body:
            entry.address = str(request_body["hp_rent_address"])
        if "hp_rent_tenant" in request_body:
            entry.tenant = str(request_body["hp_rent_tenant"])
        if "hp_rent_tenant_pan" in request_body:
            entry.tenant_pan = str(request_body["hp_rent_tenant_pan"])
        if "hp_rent_annual" in request_body:
            entry.annual_rent = float(request_body["hp_rent_annual"])
        if "hp_rent_municipal" in request_body:
            entry.municipal_tax = float(request_body["hp_rent_municipal"])
        if "hp_rent_interest" in request_body:
            entry.loan_interest = float(request_body["hp_rent_interest"])
        if "hp_rent_precon_interest" in request_body:
            entry.pre_construction_interest = float(request_body["hp_rent_precon_interest"])
        if "hp_rent_lender" in request_body:
            entry.lender_name = str(request_body["hp_rent_lender"])
        if "hp_rent_lender_pan" in request_body:
            entry.lender_pan = str(request_body["hp_rent_lender_pan"])
        if "hp_rent_share" in request_body:
            entry.ownership_pct = float(request_body["hp_rent_share"])

    # Capital gains fields
    if "equity_stcg" in request_body:
        filing.capital_gains.equity_stcg = float(request_body["equity_stcg"])
    if "equity_ltcg" in request_body:
        filing.capital_gains.equity_ltcg = float(request_body["equity_ltcg"])
    if "mf_stcg" in request_body:
        filing.capital_gains.mf_stcg = float(request_body["mf_stcg"])
    if "mf_ltcg" in request_body:
        filing.capital_gains.mf_ltcg = float(request_body["mf_ltcg"])
    if "debt_stcg" in request_body:
        filing.capital_gains.debt_stcg = float(request_body["debt_stcg"])
    if "debt_ltcg" in request_body:
        filing.capital_gains.debt_ltcg = float(request_body["debt_ltcg"])
    if "fno_profit" in request_body:
        filing.capital_gains.fno_profit = float(request_body["fno_profit"])
    if "fno_turnover" in request_body:
        filing.capital_gains.fno_turnover = float(request_body["fno_turnover"])
    if "rsu_sale" in request_body:
        filing.capital_gains.rsu_sale = float(request_body["rsu_sale"])
    if "rsu_cost" in request_body:
        filing.capital_gains.rsu_cost = float(request_body["rsu_cost"])
    if "rsu_is_ltcg" in request_body:
        filing.capital_gains.rsu_is_ltcg = bool(request_body["rsu_is_ltcg"])
    if "property_sale" in request_body:
        filing.capital_gains.property_sale = float(request_body["property_sale"])
    if "property_cost" in request_body:
        filing.capital_gains.property_cost = float(request_body["property_cost"])
    if "property_improvement" in request_body:
        filing.capital_gains.property_improvement = float(request_body["property_improvement"])
    if "property_year" in request_body:
        filing.capital_gains.property_year = str(request_body["property_year"])
    if "property_stcg" in request_body:
        filing.capital_gains.property_stcg = float(request_body["property_stcg"])
    if "property_ltcg" in request_body:
        filing.capital_gains.property_ltcg = float(request_body["property_ltcg"])
    if "gold_sale" in request_body:
        filing.capital_gains.gold_sale = float(request_body["gold_sale"])
    if "gold_cost" in request_body:
        filing.capital_gains.gold_cost = float(request_body["gold_cost"])
    if "gold_year" in request_body:
        filing.capital_gains.gold_year = str(request_body["gold_year"])

    # Deduction fields
    if "epf_contribution" in request_body:
        filing.deductions.epf_contribution = float(request_body["epf_contribution"])
    if "ppf_contribution" in request_body:
        filing.deductions.ppf_contribution = float(request_body["ppf_contribution"])
    if "elss_investment" in request_body:
        filing.deductions.elss_investment = float(request_body["elss_investment"])
    if "life_insurance" in request_body:
        filing.deductions.life_insurance = float(request_body["life_insurance"])
    if "nsc" in request_body:
        filing.deductions.nsc = float(request_body["nsc"])
    if "tuition_fees" in request_body:
        filing.deductions.tuition_fees = float(request_body["tuition_fees"])
    if "home_loan_principal" in request_body:
        filing.deductions.home_loan_principal = float(request_body["home_loan_principal"])
    if "sukanya_samriddhi" in request_body:
        filing.deductions.sukanya_samriddhi = float(request_body["sukanya_samriddhi"])
    if "tax_saver_fd" in request_body:
        filing.deductions.tax_saver_fd = float(request_body["tax_saver_fd"])
    if "nps_additional" in request_body:
        filing.deductions.nps_additional = float(request_body["nps_additional"])
    if "employer_nps" in request_body:
        filing.deductions.employer_nps_80ccd2 = float(request_body["employer_nps"])
    if "self_premium" in request_body:
        filing.deductions.self_premium = float(request_body["self_premium"])
    if "parents_premium" in request_body:
        filing.deductions.parents_premium = float(request_body["parents_premium"])
    if "preventive_health" in request_body:
        filing.deductions.preventive_health = float(request_body["preventive_health"])
    if "education_loan_interest" in request_body:
        filing.deductions.education_loan_interest = float(request_body["education_loan_interest"])
    if "ev_loan_interest" in request_body:
        filing.deductions.ev_loan_interest = float(request_body["ev_loan_interest"])
    if "donations_100_pct" in request_body:
        filing.deductions.donations_100_pct = float(request_body["donations_100_pct"])
    if "donations_50_pct" in request_body:
        filing.deductions.donations_50_pct = float(request_body["donations_50_pct"])
    if "rent_80gg" in request_body:
        filing.deductions.rent_80gg_monthly = float(request_body["rent_80gg"])
    if "rent_80gg_months" in request_body:
        filing.deductions.rent_80gg_months = int(request_body["rent_80gg_months"])
    if "disability_dependent" in request_body:
        filing.deductions.disability_dependent = float(request_body["disability_dependent"])
    if "disability_self" in request_body:
        filing.deductions.disability_self = float(request_body["disability_self"])
    if "specified_disease" in request_body:
        filing.deductions.specified_disease = float(request_body["specified_disease"])
    if "home_loan_interest" in request_body:
        filing.deductions.home_loan_interest = float(request_body["home_loan_interest"])
    if "advance_tax_paid" in request_body:
        filing.advance_tax_paid = float(request_body["advance_tax_paid"])
    if "self_assessment_tax_paid" in request_body:
        filing.self_assessment_tax_paid = float(request_body["self_assessment_tax_paid"])

    # Foreign assets — accepts full ForeignAssets structure as nested object
    if "foreign_assets" in request_body:
        from finagent.models.tax import ForeignAssets
        fa_data = request_body["foreign_assets"]
        if isinstance(fa_data, dict):
            fa_fields = {k: v for k, v in fa_data.items() if k in ForeignAssets.model_fields}
            filing.foreign_assets = ForeignAssets.model_validate(fa_fields)

    # Mark affected sections as user-overridden so assemble() won't overwrite them
    _mark_manual_input_overridden(filing, request_body)

    save_tax_filing(filing)

    return JSONResponse({
        "status": "ok",
        "message": "Manual input saved successfully",
        "assessment_year": ay,
        "fields_updated": list(request_body.keys()),
    })


@router.post("/tax/house-property/{ay}")
async def tax_house_property(ay: str, request_body: dict, user_id: int = Depends(require_auth)):
    """Save house property entries (list of properties)."""
    from finagent.models.tax import HousePropertyEntry

    filing = get_tax_filing(user_id, ay)
    if filing is None:
        filing = TaxFiling(user_id=user_id, assessment_year=ay)

    properties_data = request_body.get("house_properties", [])
    entries = []
    for p in properties_data:
        entry = HousePropertyEntry(
            property_type=str(p.get("property_type", "self_occupied")),
            address=str(p.get("address", "")),
            ownership_pct=float(p.get("ownership_pct", 100)),
            coowner=str(p.get("coowner", "")),
            coowner_pan=str(p.get("coowner_pan", "")),
            tenant=str(p.get("tenant", "")),
            tenant_pan=str(p.get("tenant_pan", "")),
            annual_rent=float(p.get("annual_rent", 0)),
            municipal_tax=float(p.get("municipal_tax", 0)),
            loan_interest=float(p.get("loan_interest", 0)),
            pre_construction_interest=float(p.get("pre_construction_interest", 0)),
            lender_name=str(p.get("lender_name", "")),
            lender_pan=str(p.get("lender_pan", "")),
            loan_date=str(p.get("loan_date", "")),
        )
        entries.append(entry)

    filing.house_property.properties = entries
    save_tax_filing(filing)

    return JSONResponse({
        "status": "ok",
        "message": f"{len(entries)} properties saved",
        "assessment_year": ay,
    })


@router.get("/tax/personal-info/{ay}")
async def tax_personal_info_get(ay: str, user_id: int = Depends(require_auth)):
    """Return saved personal info for a filing, if any."""
    filing = get_tax_filing(user_id, ay)
    if filing is None:
        return JSONResponse({"status": "ok", "personal_info": None})

    return JSONResponse({
        "status": "ok",
        "personal_info": _serialize(filing.personal_info),
    })


@router.post("/tax/personal-info/{ay}")
async def tax_personal_info_save(ay: str, request_body: dict, user_id: int = Depends(require_auth)):
    """Save personal info to the tax filing."""
    filing = get_tax_filing(user_id, ay)
    if filing is None:
        filing = TaxFiling(user_id=user_id, assessment_year=ay)

    pi = filing.personal_info
    if "name" in request_body:
        pi.name = str(request_body["name"])
    if "first_name" in request_body:
        pi.first_name = str(request_body["first_name"])
    if "middle_name" in request_body:
        pi.middle_name = str(request_body["middle_name"])
    if "last_name" in request_body:
        pi.last_name = str(request_body["last_name"])
    if "pan" in request_body:
        pi.pan = str(request_body["pan"])
    if "aadhaar" in request_body:
        pi.aadhaar = str(request_body["aadhaar"])
    if "dob" in request_body:
        pi.dob = str(request_body["dob"])
    if "mobile" in request_body:
        pi.mobile = str(request_body["mobile"])
    if "email" in request_body:
        pi.email = str(request_body["email"])
    if "address" in request_body:
        pi.address = str(request_body["address"])
    if "city" in request_body:
        pi.city = str(request_body["city"])
    if "state" in request_body:
        pi.state = str(request_body["state"])
    if "pin_code" in request_body:
        pi.pin_code = str(request_body["pin_code"])
    if "bank_name" in request_body:
        pi.bank_name = str(request_body["bank_name"])
    if "bank_account" in request_body:
        pi.bank_account = str(request_body["bank_account"])
    if "bank_ifsc" in request_body:
        pi.bank_ifsc = str(request_body["bank_ifsc"])
    if "bank_type" in request_body:
        pi.bank_type = str(request_body["bank_type"])

    # Handle section confirmations
    if "confirm_section" in request_body:
        section = str(request_body["confirm_section"])
        if section not in pi.confirmed_sections:
            pi.confirmed_sections.append(section)
    if "unconfirm_section" in request_body:
        section = str(request_body["unconfirm_section"])
        if section in pi.confirmed_sections:
            pi.confirmed_sections.remove(section)

    save_tax_filing(filing)

    return JSONResponse({
        "status": "ok",
        "message": "Personal info saved",
        "assessment_year": ay,
    })


# ---------------------------------------------------------------------------
# Regime choice, soft-delete (clear), manual section confirm
# ---------------------------------------------------------------------------


class RegimeChoiceRequest(BaseModel):
    regime: str | None  # "old" | "new" | null (auto)


class ManualConfirmRequest(BaseModel):
    section: str


@router.post("/tax/regime/{ay}")
async def set_preferred_regime(
    ay: str,
    body: RegimeChoiceRequest,
    user_id: int = Depends(require_auth),
):
    """Set or clear the user's explicit regime preference.

    Pass regime="old"|"new" to lock in a choice, or regime=null to revert to
    auto-recommendation (lower-tax regime wins on next compute).
    """
    from finagent.models.tax import TaxRegime
    from finagent.tax import service

    regime = None
    if body.regime is not None:
        try:
            regime = TaxRegime(body.regime)
        except ValueError:
            raise HTTPException(status_code=422, detail=f"Invalid regime '{body.regime}'. Use 'old' or 'new'.")

    try:
        filing = service.set_preferred_regime(user_id, ay, regime)
    except service.FilingNotFound:
        raise HTTPException(status_code=404, detail=f"No filing for AY {ay}")

    return JSONResponse({
        "status": "ok",
        "preferred_regime": filing.preferred_regime.value if filing.preferred_regime else None,
        "recommended_regime": filing.recommended_regime.value if filing.recommended_regime else None,
    })


@router.delete("/tax/filing/{ay}")
async def clear_filing(ay: str, user_id: int = Depends(require_auth)):
    """Soft-delete the filing for this assessment year.

    The data is preserved in the DB for audit but excluded from all reads.
    The user can start a fresh filing via the normal flow.
    """
    from finagent.tax import service

    try:
        service.clear_filing(user_id, ay)
    except service.FilingNotFound:
        raise HTTPException(status_code=404, detail=f"No active filing for AY {ay}")

    return JSONResponse({"status": "ok", "message": f"Filing for AY {ay} cleared."})


@router.delete("/tax/documents/{ay}/{doc_id}")
async def remove_document(ay: str, doc_id: int, user_id: int = Depends(require_auth)):
    """Shelve a single uploaded document and re-assemble the filing.

    The document record is soft-archived (shelved_at set). The filing is
    re-assembled from the remaining active documents and saved so the agent
    sees updated values immediately.
    """
    from finagent.storage.tax_ops import shelve_one_document, list_tax_documents, get_tax_filing
    from finagent.tax.io import assemble

    shelved = shelve_one_document(user_id, ay, doc_id)
    if shelved is None:
        raise HTTPException(status_code=404, detail="Document not found or already removed.")

    # Re-assemble filing from remaining active docs
    filing = get_tax_filing(user_id, ay)
    if filing is not None:
        documents = list_tax_documents(user_id, ay)
        # Reset employer_salaries so assemble() rebuilds from scratch (removed doc gone)
        filing.employer_salaries = []
        filing = assemble(user_id, parsed_documents=documents, base=filing)
        save_tax_filing(filing)

    return JSONResponse({"status": "ok", "doc_id": doc_id, "filename": shelved["filename"]})


@router.post("/tax/confirm-section/{ay}")
async def manual_confirm_section(
    ay: str,
    body: ManualConfirmRequest,
    user_id: int = Depends(require_auth),
):
    """Manually confirm a section without agent verification (UI fallback).

    Auto-generates 'user_confirmed' judgements for every non-zero field.
    Use when the agent times out or fails to complete tax_confirm_section.
    """
    from finagent.tax import service

    try:
        filing = service.quick_confirm_section(user_id, ay, body.section)
    except service.FilingNotFound:
        raise HTTPException(status_code=404, detail=f"No filing for AY {ay}")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    remaining = filing.get_unconfirmed_sections()
    return JSONResponse({
        "status": "ok",
        "section": body.section,
        "confirmed_at": filing.section_confirmations[body.section].confirmed_at,
        "remaining_sections": remaining,
        "all_confirmed": len(remaining) == 0,
    })


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


_DOC_TYPE_TO_CONNECTOR = {
    "form16": Form16Connector,
    "ais": AISConnector,
    "bank_interest": BankInterestConnector,
}


def _parse_with_hint(file_path: Path, password: str, doc_type: str) -> tuple[str, list]:
    """Parse file using explicit doc_type hint, falling back to auto-detection."""
    if doc_type and doc_type in _DOC_TYPE_TO_CONNECTOR:
        connector = _DOC_TYPE_TO_CONNECTOR[doc_type]()
        return connector.target_domain(), connector.parse(file_path, password)
    return _tax_registry.parse(file_path, password)


def _get_recommendation_reason_safe(filing) -> str:
    """Get recommendation reason without raising."""
    try:
        if filing.recommended_regime is not None:
            return get_recommendation_reason(filing)
    except Exception:
        pass
    return ""


def _ensure_filing_exists(user_id: int, assessment_year: str) -> None:
    """Create a draft filing if one doesn't exist for this user/AY."""
    existing = get_tax_filing(user_id, assessment_year)
    if existing is None:
        filing = TaxFiling(user_id=user_id, assessment_year=assessment_year)
        save_tax_filing(filing)


def _detect_doc_type(parsed_objects: list) -> str:
    """Infer document type from parsed result objects."""
    if not parsed_objects:
        return "unknown"
    first = parsed_objects[0]
    class_name = type(first).__name__
    if "Form16" in class_name:
        return "form16"
    if "BankInterest" in class_name:
        return "bank_interest_certificate"
    if "AIS" in class_name:
        return "ais"
    return "unknown"


def _extract_confidence(parsed_objects: list) -> float:
    """Extract confidence score from parsed results."""
    if not parsed_objects:
        return 0.0
    first = parsed_objects[0]
    if hasattr(first, "confidence"):
        return first.confidence
    return 0.7


def _apply_form16_to_filing(user_id: int, assessment_year: str, parsed_objects: list) -> None:
    """Apply parsed Form 16 data to the TaxFiling at upload time.

    Clears user overrides for form16 sections (fresh upload wins), applies the
    parsed objects via apply_form16, then runs full assemble() over all docs so
    DB stays authoritative.
    """
    from finagent.connectors.form16 import Form16Result
    from finagent.tax.io import apply_form16, assemble, DOC_TYPE_TO_SECTIONS
    from finagent.storage.tax_ops import list_tax_documents

    form16_results = [obj for obj in parsed_objects if isinstance(obj, Form16Result)]
    if not form16_results:
        return

    filing = get_tax_filing(user_id, assessment_year)
    if filing is None:
        return

    # Fresh form16 upload clears manual overrides for salary + deductions
    for section in DOC_TYPE_TO_SECTIONS.get("form16", []):
        if section in filing.user_overridden_sections:
            filing.user_overridden_sections.remove(section)

    apply_form16(filing, form16_results)

    # Full assemble to merge any other doc types already uploaded
    documents = list_tax_documents(user_id, assessment_year)
    filing = assemble(user_id, parsed_documents=documents, base=filing)
    save_tax_filing(filing)

    best = max(form16_results, key=lambda r: r.confidence)
    log.info(
        f"Applied Form 16 data to filing: employer={best.salary.employer_name}, "
        f"gross_salary=₹{best.salary.gross_salary:,.0f}"
    )


def _apply_ais_to_filing(user_id: int, assessment_year: str, parsed_objects: list) -> None:
    """AIS data is stored in tax_documents only (immutable source layer).

    Reconciliation between AIS and Form 16 is handled by the Arth agent
    conversationally — it reads both sources via tax_get_form16_data / tax_get_ais_data
    tools and updates the final filing based on user decisions.

    This function is intentionally a no-op now. The raw AIS extraction is already
    persisted in tax_documents.extraction_json by the upload handler.
    """
    log.info(
        f"AIS uploaded for user={user_id} AY={assessment_year} — "
        "stored in tax_documents (agent will reconcile)"
    )
