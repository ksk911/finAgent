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
        "income": {
            "salary": _serialize(filing.salary),
            "capital_gains": _serialize(filing.capital_gains),
            "other_income": _serialize(filing.other_income),
        },
        "deductions": _serialize(filing.deductions),
        "computation": {
            "old_regime": _serialize(filing.old_regime),
            "new_regime": _serialize(filing.new_regime),
            "recommended_regime": filing.recommended_regime.value if filing.recommended_regime else None,
            "savings_from_recommendation": filing.savings_from_recommendation,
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

        # Run validation
        validation_errors: list[str] = []
        try:
            from finagent.tax.engine.validator import validate_filing
            validation_errors, _ = validate_filing(filing)
        except (ImportError, NotImplementedError):
            # Validator not built — basic checks only
            if filing.salary.gross_salary <= 0:
                validation_errors.append(
                    "Gross salary is zero — Form 16 may not be parsed."
                )

        if validation_errors:
            raise HTTPException(
                status_code=400,
                detail={
                    "message": "Cannot export ITR JSON — validation errors exist",
                    "errors": validation_errors,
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

        # Persist
        filing.itr_json = itr_json
        filing.status = "exported"
        save_tax_filing(filing)

    return JSONResponse(
        content=filing.itr_json,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="ITR_{ay}.json"'},
    )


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

    # Other income fields
    if "savings_interest" in request_body:
        filing.other_income.savings_interest = float(request_body["savings_interest"])
    if "fd_interest" in request_body:
        filing.other_income.fd_interest = float(request_body["fd_interest"])
    if "rd_interest" in request_body:
        filing.other_income.rd_interest = float(request_body["rd_interest"])
    if "dividend_income" in request_body:
        filing.other_income.dividend_income = float(request_body["dividend_income"])
    if "rental_income" in request_body:
        filing.other_income.rental_income = float(request_body["rental_income"])
    if "rental_municipal_tax" in request_body:
        filing.other_income.rental_municipal_tax = float(request_body["rental_municipal_tax"])
    if "other_sources" in request_body:
        filing.other_income.other_sources = float(request_body["other_sources"])

    # Capital gains fields
    if "equity_stcg" in request_body:
        filing.capital_gains.equity_stcg = float(request_body["equity_stcg"])
    if "equity_ltcg" in request_body:
        filing.capital_gains.equity_ltcg = float(request_body["equity_ltcg"])
    if "debt_stcg" in request_body:
        filing.capital_gains.debt_stcg = float(request_body["debt_stcg"])
    if "debt_ltcg" in request_body:
        filing.capital_gains.debt_ltcg = float(request_body["debt_ltcg"])
    if "property_stcg" in request_body:
        filing.capital_gains.property_stcg = float(request_body["property_stcg"])
    if "property_ltcg" in request_body:
        filing.capital_gains.property_ltcg = float(request_body["property_ltcg"])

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
    if "self_premium" in request_body:
        filing.deductions.self_premium = float(request_body["self_premium"])
    if "parents_premium" in request_body:
        filing.deductions.parents_premium = float(request_body["parents_premium"])
    if "education_loan_interest" in request_body:
        filing.deductions.education_loan_interest = float(request_body["education_loan_interest"])
    if "donations_100_pct" in request_body:
        filing.deductions.donations_100_pct = float(request_body["donations_100_pct"])
    if "donations_50_pct" in request_body:
        filing.deductions.donations_50_pct = float(request_body["donations_50_pct"])
    if "home_loan_interest" in request_body:
        filing.deductions.home_loan_interest = float(request_body["home_loan_interest"])

    save_tax_filing(filing)

    return JSONResponse({
        "status": "ok",
        "message": "Manual input saved successfully",
        "assessment_year": ay,
        "fields_updated": list(request_body.keys()),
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
