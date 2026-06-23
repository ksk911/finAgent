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
    """Recursively serialize dataclasses/enums to JSON-safe dicts."""
    if obj is None:
        return None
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
    documents = list_tax_documents(user_id, ay)

    form16_data = None
    ais_data = None
    other_docs = []

    for doc in sorted(documents, key=lambda d: d.get("uploaded_at", ""), reverse=True):
        if doc["doc_type"] == "form16" and form16_data is None:
            form16_data = doc.get("extraction_json")
        elif doc["doc_type"] == "ais" and ais_data is None:
            ais_data = doc.get("extraction_json")
        elif doc["doc_type"] == "other":
            other_docs.append({
                "id": doc["id"],
                "filename": doc["filename"],
                "uploaded_at": doc.get("uploaded_at"),
                "parsed": doc.get("extraction_json"),
            })

    return JSONResponse({
        "status": "ok",
        "form16": form16_data,
        "ais": ais_data,
        "other": other_docs,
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
        },
        "deductions": _serialize(filing.deductions),
        "computation": {
            "old_regime": _serialize(filing.old_regime),
            "new_regime": _serialize(filing.new_regime),
            "recommended_regime": filing.recommended_regime.value if filing.recommended_regime else None,
            "savings_from_recommendation": filing.savings_from_recommendation,
            "recommendation_reason": _get_recommendation_reason_safe(filing),
        },
        "validation_errors": filing.validation_errors,
        "validation_warnings": filing.validation_warnings,
    }

    return JSONResponse({"status": "ok", "summary": summary})


@router.get("/tax/documents/{ay}")
async def tax_documents(ay: str, user_id: int = Depends(require_auth)):
    """List uploaded documents with status for an assessment year."""
    documents = list_tax_documents(user_id, ay)
    return JSONResponse({"status": "ok", "documents": documents})


@router.post("/tax/compute/{ay}")
async def tax_compute(ay: str, user_id: int = Depends(require_auth)):
    """Run assembler + reconciler + regime optimizer. Return comparison."""
    filing = get_tax_filing(user_id, ay)
    if filing is None:
        raise HTTPException(status_code=404, detail=f"No tax filing found for AY {ay}")

    # Try assembler (may not be implemented yet)
    try:
        from finagent.tax.assembler import assemble

        documents = list_tax_documents(user_id, ay)
        parsed_docs = [doc.get("extraction_json", {}) for doc in documents]
        filing = assemble(user_id, parsed_docs)
    except NotImplementedError:
        log.info("Assembler not yet implemented — proceeding with existing filing data")
    except Exception as e:
        log.warning(f"Assembler failed: {e}")

    # Populate advance tax / self-assessment tax from AIS
    try:
        documents = list_tax_documents(user_id, ay)
        for doc in documents:
            if doc.get("doc_type") == "ais":
                ais_json = doc.get("extraction_json", {})
                # AIS extraction can be: a dict with "ais_data" key,
                # a list containing such a dict, or a flat dict
                ais_data = None
                if isinstance(ais_json, list) and len(ais_json) > 0:
                    ais_data = ais_json[0].get("ais_data", ais_json[0])
                elif isinstance(ais_json, dict):
                    ais_data = ais_json.get("ais_data", ais_json)
                if ais_data:
                    if ais_data.get("advance_tax_paid", 0) > 0:
                        filing.advance_tax_paid = float(ais_data["advance_tax_paid"])
                    if ais_data.get("self_assessment_tax_paid", 0) > 0:
                        filing.self_assessment_tax_paid = float(ais_data["self_assessment_tax_paid"])
                break
    except Exception as e:
        log.info(f"AIS advance tax lookup skipped: {e}")

    # Try reconciler (may not be implemented yet)
    issues = []
    try:
        from finagent.tax.reconciler import reconcile

        issues = reconcile(filing)
        filing.validation_warnings = [
            issue.message for issue in issues if issue.severity.value == "warning"
        ]
        filing.validation_errors = [
            issue.message for issue in issues if issue.severity.value == "error"
        ]
    except NotImplementedError:
        log.info("Reconciler not yet implemented — skipping reconciliation")
    except Exception as e:
        log.warning(f"Reconciler failed: {e}")

    # Regime optimizer (implemented)
    try:
        filing = compare_regimes(filing)
        filing.determine_itr_form()
        filing.status = "computed"
        save_tax_filing(filing)
    except Exception as e:
        log.error(f"Regime optimizer failed: {e}\n{traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=f"Tax computation failed: {str(e)}")

    reason = ""
    try:
        reason = get_recommendation_reason(filing)
    except Exception:
        pass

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
    filing = get_tax_filing(user_id, ay)
    if filing is None:
        raise HTTPException(status_code=404, detail=f"No tax filing found for AY {ay}")

    # Gate: personal info sections must be confirmed before export
    required_sections = {"identity", "address", "bank"}
    confirmed = set(filing.personal_info.confirmed_sections)
    missing = required_sections - confirmed
    if missing:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Cannot export ITR JSON — personal info sections not confirmed",
                "missing_sections": sorted(missing),
                "hint": "Please confirm your identity, address, and bank details in the Personal Info tab before downloading.",
            },
        )

    # Gate: all non-zero income/deduction sections must be verified by Arth
    unconfirmed_income = filing.get_unconfirmed_sections()
    if unconfirmed_income:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Cannot export ITR JSON — income/deduction sections not verified by Arth",
                "unconfirmed_sections": unconfirmed_income,
                "hint": "Click 'Verify with Arth' on each section or ask Arth to verify your income and deductions before downloading.",
            },
        )

    if filing.validation_errors:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Cannot export ITR JSON — validation errors exist",
                "errors": filing.validation_errors,
            },
        )

    # If filing is computed but ITR JSON hasn't been generated yet, build it now
    if filing.itr_json is None:
        if filing.status not in ("computed", "validated", "exported"):
            raise HTTPException(
                status_code=400,
                detail=f"Filing status is '{filing.status}'. Run /tax/compute first to compute taxes before exporting.",
            )

        # Layer 1: Pre-generation validation (filing data checks)
        from finagent.tax.engine.validator import validate_filing, validate_itr_json

        validation_errors, validation_warnings = validate_filing(filing)

        if validation_errors:
            raise HTTPException(
                status_code=400,
                detail={
                    "message": "Cannot export ITR JSON — validation errors exist",
                    "errors": validation_errors,
                    "warnings": validation_warnings,
                },
            )

        # Generate ITR JSON
        itr_json = None
        if filing.itr_form is None:
            raise HTTPException(
                status_code=400,
                detail="ITR form type has not been determined yet. The agent must confirm whether ITR-1 or ITR-2 applies before export.",
            )
        itr_form = filing.itr_form.value
        try:
            if filing.itr_form.value == "ITR-1":
                from finagent.tax.engine.itr1_builder import build_itr1_json
                itr_json = build_itr1_json(filing)
            else:
                from finagent.tax.engine.itr2_builder import build_itr2_json
                itr_json = build_itr2_json(filing)
        except (ImportError, NotImplementedError):
            # Builder not available yet — generate a placeholder
            itr_json = {
                "status": "builder_not_implemented",
                "message": f"{itr_form} builder available in Phase 3b.",
                "assessment_year": ay,
                "itr_form": itr_form,
            }
        except Exception as e:
            log.error(f"ITR builder failed: {e}\n{traceback.format_exc()}")
            raise HTTPException(
                status_code=500,
                detail=f"Failed to generate {itr_form} JSON: {str(e)}",
            )

        # Layer 2: Post-generation schema validation (CBDT JSON Schema)
        schema_errors, schema_warnings = validate_itr_json(itr_json, itr_form)
        if schema_errors:
            log.error(
                f"ITR_SCHEMA_FAILURE user={user_id} ay={ay} form={itr_form} "
                f"error_count={len(schema_errors)} "
                f"first_error={schema_errors[0][:150] if schema_errors else ''}"
            )
            # Persist the failure on the filing so we can track it
            filing.validation_errors = schema_errors[:20]
            filing.validation_warnings = schema_warnings[:10]
            save_tax_filing(filing)

            raise HTTPException(
                status_code=500,
                detail={
                    "message": f"Generated {itr_form} JSON has schema errors — cannot be uploaded to portal",
                    "errors": schema_errors[:20],  # Cap at 20 to avoid huge responses
                    "warnings": schema_warnings[:10],
                    "hint": "This is a system issue, not something you did wrong. Our team has been notified.",
                },
            )

        # Layer 3: CBDT e-Filing business rules validation
        from finagent.tax.engine.validator import validate_cbdt_rules
        cbdt_errors, cbdt_warnings = validate_cbdt_rules(itr_json, itr_form)
        if cbdt_errors:
            log.error(
                f"ITR_CBDT_FAILURE user={user_id} ay={ay} form={itr_form} "
                f"error_count={len(cbdt_errors)} "
                f"first_error={cbdt_errors[0][:150] if cbdt_errors else ''}"
            )
            filing.validation_errors = cbdt_errors[:20]
            filing.validation_warnings = cbdt_warnings[:10]
            save_tax_filing(filing)

            raise HTTPException(
                status_code=500,
                detail={
                    "message": f"Generated {itr_form} JSON fails CBDT portal validation rules — cannot be uploaded",
                    "errors": cbdt_errors[:20],
                    "warnings": cbdt_warnings[:10],
                    "hint": "This is a system issue, not something you did wrong. Our team has been notified.",
                },
            )

        # All validations passed — persist
        filing.itr_json = itr_json
        filing.status = "exported"
        filing.validation_warnings = validation_warnings + schema_warnings + cbdt_warnings
        save_tax_filing(filing)

    return JSONResponse(
        content=filing.itr_json,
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
    """Update the TaxFiling with salary and deductions from parsed Form 16 data.

    Acts as a lightweight assembler — directly applies Form16Result data to the filing.
    This bridges the gap until the full assembler (task 5.2) is implemented.
    """
    from finagent.connectors.form16 import Form16Result

    form16_results = [obj for obj in parsed_objects if isinstance(obj, Form16Result)]
    if not form16_results:
        return

    filing = get_tax_filing(user_id, assessment_year)
    if filing is None:
        return

    # Use the best extraction (highest confidence)
    best = max(form16_results, key=lambda r: r.confidence)

    filing.salary = best.salary
    filing.deductions = best.deductions
    save_tax_filing(filing)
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
