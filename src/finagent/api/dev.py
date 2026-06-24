"""Dev routes — seed and reset for development/testing."""
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from finagent.models.goal import Goal
from finagent.storage import reconcile_and_save, clear_mf_assets, save_goal, clear_goals
from finagent.api.deps import _DEV_MODE, _DEV_TOKEN, _get_dev_user_id, DEMO_USER_ID

log = logging.getLogger("finagent")
router = APIRouter(tags=["dev"])


@router.get("/dev/login")
async def dev_login():
    """Set the dev session cookie and redirect to /app. DEV_MODE only."""
    if not _DEV_MODE:
        raise HTTPException(status_code=404)
    resp = RedirectResponse(url="/app")
    resp.set_cookie("session", _DEV_TOKEN, max_age=7 * 86400, httponly=False, samesite="lax")
    return resp


@router.post("/dev/seed")
async def dev_seed():
    if not _DEV_MODE:
        raise HTTPException(status_code=404)
    from finagent.api.holdings import demo
    from finagent.storage import load_mf_assets
    demo_holdings = load_mf_assets(DEMO_USER_ID)
    if not demo_holdings:
        await demo()
        demo_holdings = load_mf_assets(DEMO_USER_ID)
    dev_uid = _get_dev_user_id()
    clear_mf_assets(dev_uid)
    reconcile_and_save(dev_uid, "mf", demo_holdings, source_detail="demo")
    clear_goals(dev_uid)
    sample_goals = [
        Goal(user_id=dev_uid, name="Retirement at 50", template="retirement", target_amount=5_000_000, target_date="2048-01-01",
             linked_folios=[{"folio": "DEMO-001/Parag Parikh Flexi Cap Fund - Direct Plan - Growth", "pct": 40},
                            {"folio": "DEMO-004/ICICI Prudential Balanced Advantage Fund - Direct Plan - Growth", "pct": 60}]),
        Goal(user_id=dev_uid, name="Dream Home", template="house", target_amount=3_000_000, target_date="2030-06-01",
             linked_folios=[{"folio": "DEMO-002/HDFC Mid-Cap Opportunities Fund - Direct Plan - Growth", "pct": 50},
                            {"folio": "DEMO-006/HDFC Corporate Bond Fund - Direct Plan - Growth", "pct": 50}]),
        Goal(user_id=dev_uid, name="Emergency Fund", template="emergency", target_amount=300_000, target_date="2027-01-01",
             linked_folios=[{"folio": "DEMO-006/HDFC Corporate Bond Fund - Direct Plan - Growth", "pct": 100}]),
    ]
    for g in sample_goals:
        save_goal(g)
    log.info(f"DEV_MODE: seeded {len(demo_holdings)} holdings + {len(sample_goals)} goals for dev user {dev_uid}")
    return JSONResponse({"status": "ok", "holdings_count": len(demo_holdings), "goals_count": len(sample_goals)})


@router.post("/dev/reset")
async def dev_reset():
    if not _DEV_MODE:
        raise HTTPException(status_code=404)
    dev_uid = _get_dev_user_id()
    clear_mf_assets(dev_uid)
    clear_goals(dev_uid)
    log.info(f"DEV_MODE: cleared dev user {dev_uid}")
    return JSONResponse({"status": "ok"})


@router.post("/dev/tax-seed")
async def dev_tax_seed(request: Request):
    """Seed Form 16 and AIS data for tax testing. DEV_MODE only.

    Seeds for the currently logged-in user (not hardcoded dev user).
    Overwrites any existing tax data for that user + assessment year.

    Accepts JSON with 'form16' and/or 'ais' keys.
    Stores them as parsed documents (same as if uploaded via Tax tab)
    and updates the TaxFiling accordingly.

    Body format:
    {
      "assessment_year": "2026-27",  // optional, defaults to 2026-27
      "form16": {
        "employer_name": "...",
        "employer_tan": "...",
        "gross_salary": 1800000,
        "perquisites": 0,
        "profits_in_lieu": 0,
        "hra_exemption": 120000,
        "lta_exemption": 0,
        "other_exemptions": 0,
        "standard_deduction": 75000,
        "professional_tax": 2400,
        "entertainment_allowance": 0,
        "tds_deducted": 180000,
        "tds_deposited": 180000,
        "epf_contribution": 121200,
        "ppf_contribution": 0,
        "elss_investment": 0,
        "life_insurance": 0,
        "nsc": 0,
        "tuition_fees": 0,
        "home_loan_principal": 0,
        "sukanya_samriddhi": 0,
        "tax_saver_fd": 0,
        "nps_additional": 50000,
        "self_premium": 25000,
        "parents_premium": 0,
        "education_loan_interest": 0,
        "donations_100_pct": 0,
        "donations_50_pct": 0,
        "home_loan_interest": 0
      },
      "ais": {
        "salary_entries": [
          {"employer_name": "...", "employer_tan": "...", "amount_paid": 1800000, "tds_deducted": 180000}
        ],
        "interest_entries": [
          {"payer_name": "HDFC Bank", "payer_tan": "...", "interest_amount": 45000, "tds_deducted": 4500, "type": "fd"},
          {"payer_name": "ICICI Bank", "payer_tan": "...", "interest_amount": 12400, "tds_deducted": 0, "type": "savings"}
        ],
        "dividend_entries": [
          {"payer_name": "Infosys Ltd", "amount": 5000, "tds_deducted": 0}
        ],
        "capital_gains_entries": [],
        "other_entries": [],
        "advance_tax_paid": 0,
        "self_assessment_tax_paid": 0
      }
    }
    """
    if not _DEV_MODE:
        raise HTTPException(status_code=404)

    from finagent.api.deps import get_user_id
    body = await request.json()
    # Use the currently logged-in user (falls back to dev user if no session)
    uid = get_user_id(request)
    if uid is None:
        uid = _get_dev_user_id()
    ay = body.get("assessment_year", "2026-27")

    # Clear existing tax data for this user + AY (overwrite semantics)
    from finagent.storage.database import get_session as _get_db_session
    from finagent.storage.models import TaxFilingRecord, TaxDocumentRecord
    with _get_db_session() as db:
        db.query(TaxDocumentRecord).filter(
            TaxDocumentRecord.user_id == uid,
            TaxDocumentRecord.assessment_year == ay,
        ).delete()
        db.query(TaxFilingRecord).filter(
            TaxFilingRecord.user_id == uid,
            TaxFilingRecord.assessment_year == ay,
        ).delete()
        db.commit()

    from finagent.models.tax import TaxFiling, SalaryIncome, Deductions
    from finagent.storage.tax_ops import (
        save_tax_filing,
        save_tax_document,
        get_tax_filing,
        update_filing_status,
    )

    # Ensure a draft filing exists
    filing = get_tax_filing(uid, ay)
    if filing is None:
        filing = TaxFiling(user_id=uid, assessment_year=ay)
        save_tax_filing(filing)

    results = {"assessment_year": ay, "form16_seeded": False, "ais_seeded": False}

    # ── Form 16 data ──
    form16_data = body.get("form16")
    if form16_data:
        # Build the extraction JSON in the same format as Form16Connector produces
        salary_fields = {
            "employer_name": form16_data.get("employer_name", ""),
            "employer_tan": form16_data.get("employer_tan", ""),
            "assessment_year": ay,
            "gross_salary": form16_data.get("gross_salary", 0),
            "perquisites": form16_data.get("perquisites", 0),
            "profits_in_lieu": form16_data.get("profits_in_lieu", 0),
            "hra_exemption": form16_data.get("hra_exemption", 0),
            "lta_exemption": form16_data.get("lta_exemption", 0),
            "other_exemptions": form16_data.get("other_exemptions", 0),
            "standard_deduction": form16_data.get("standard_deduction", 75000),
            "professional_tax": form16_data.get("professional_tax", 0),
            "entertainment_allowance": form16_data.get("entertainment_allowance", 0),
            "tds_deducted": form16_data.get("tds_deducted", 0),
            "tds_deposited": form16_data.get("tds_deposited", 0),
        }
        deductions_fields = {
            "epf_contribution": form16_data.get("epf_contribution", 0),
            "ppf_contribution": form16_data.get("ppf_contribution", 0),
            "elss_investment": form16_data.get("elss_investment", 0),
            "life_insurance": form16_data.get("life_insurance", 0),
            "nsc": form16_data.get("nsc", 0),
            "tuition_fees": form16_data.get("tuition_fees", 0),
            "home_loan_principal": form16_data.get("home_loan_principal", 0),
            "sukanya_samriddhi": form16_data.get("sukanya_samriddhi", 0),
            "tax_saver_fd": form16_data.get("tax_saver_fd", 0),
            "nps_additional": form16_data.get("nps_additional", 0),
            "self_premium": form16_data.get("self_premium", 0),
            "parents_premium": form16_data.get("parents_premium", 0),
            "preventive_health": form16_data.get("preventive_health", 0),
            "education_loan_interest": form16_data.get("education_loan_interest", 0),
            "donations_100_pct": form16_data.get("donations_100_pct", 0),
            "donations_50_pct": form16_data.get("donations_50_pct", 0),
            "savings_interest_deduction": form16_data.get("savings_interest_deduction", 0),
            "home_loan_interest": form16_data.get("home_loan_interest", 0),
        }

        extraction_json = [{
            "salary": salary_fields,
            "deductions": deductions_fields,
            "confidence": 0.95,
        }]

        save_tax_document(
            user_id=uid,
            ay=ay,
            filename="test-form16.pdf",
            doc_type="form16",
            extraction_result=extraction_json,
            confidence=0.95,
        )

        # Also update the TaxFiling with salary + deductions (like _apply_form16_to_filing)
        filing = get_tax_filing(uid, ay)
        filing.salary = SalaryIncome(**salary_fields)
        filing.deductions = Deductions(**{k: v for k, v in deductions_fields.items()})
        save_tax_filing(filing)

        results["form16_seeded"] = True
        log.info(f"DEV_MODE: seeded Form 16 data for user={uid} AY={ay}")

    # ── AIS data ──
    ais_data = body.get("ais")
    if ais_data:
        # Store as extraction JSON in the same format as AISConnector produces
        extraction_json = [{
            "ais_data": {
                "pan": ais_data.get("pan", "ABCDE1234F"),
                "aadhaar": ais_data.get("aadhaar", ""),
                "name": ais_data.get("name", "Test User"),
                "dob": ais_data.get("dob", ""),
                "mobile": ais_data.get("mobile", ""),
                "email": ais_data.get("email", ""),
                "address": ais_data.get("address", ""),
                "assessment_year": ay,
                "salary_entries": ais_data.get("salary_entries", []),
                "interest_entries": ais_data.get("interest_entries", []),
                "dividend_entries": ais_data.get("dividend_entries", []),
                "capital_gains_entries": ais_data.get("capital_gains_entries", []),
                "other_entries": ais_data.get("other_entries", []),
                "advance_tax_paid": ais_data.get("advance_tax_paid", 0),
                "self_assessment_tax_paid": ais_data.get("self_assessment_tax_paid", 0),
                "total_tds_reported": ais_data.get("total_tds_reported", 0),
            },
            "confidence": 0.90,
        }]

        save_tax_document(
            user_id=uid,
            ay=ay,
            filename="test-ais.json",
            doc_type="ais",
            extraction_result=extraction_json,
            confidence=0.90,
        )

        results["ais_seeded"] = True
        log.info(f"DEV_MODE: seeded AIS data for user={uid} AY={ay}")

    # Update filing status
    update_filing_status(uid, ay, "documents_parsed")
    results["status"] = "ok"

    return JSONResponse(results)


@router.get("/dev/impersonate/{user_id}")
async def dev_impersonate(user_id: int, request: Request):
    """Impersonate any user by their user_id. DEV_MODE only.

    Sets a session cookie that authenticates as the given user.
    Use this to see exactly what a user sees in the UI.

    Usage:
      - Browser: visit https://beta.askarth.com/dev/impersonate/4
        → sets cookie, redirects to /app
      - curl: curl -c cookies.txt https://beta.askarth.com/dev/impersonate/4
        → stores session cookie for subsequent requests

    To return to the dev user:
      visit /dev/login (sets the arth-dev cookie back)
    """
    if not _DEV_MODE:
        raise HTTPException(status_code=404)

    from finagent.storage import get_user_name
    from finagent.api.session import _SESSIONS, _SESSION_TTL
    import secrets
    import time

    # Verify user exists
    name = get_user_name(user_id)
    if not name:
        raise HTTPException(status_code=404, detail=f"User {user_id} not found")

    # Create a session token that maps to this user's google_id
    # We need to inject a session that get_session_user() will resolve
    # and that get_user_id() will map to the correct user_id
    from finagent.storage.database import get_session as get_db_session
    from finagent.storage.models import User
    with get_db_session() as db:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(status_code=404, detail=f"User {user_id} not found")
        google_id = user.google_id
        email = user.email
        picture = getattr(user, "picture", "")

    token = f"impersonate-{secrets.token_urlsafe(16)}"
    _SESSIONS[token] = {
        "google_id": google_id,
        "email": email,
        "name": name,
        "picture": picture,
        "expires": time.time() + _SESSION_TTL,
    }

    log.info(f"DEV_MODE: impersonating user_id={user_id} name={name} email={email}")

    # Check if this is a browser request (Accept: text/html) or API request
    accept = request.headers.get("accept", "")
    if "text/html" in accept:
        resp = RedirectResponse(url="/app")
    else:
        resp = JSONResponse({
            "status": "ok",
            "impersonating": {"user_id": user_id, "name": name, "email": email},
            "token": token,
        })

    resp.set_cookie("session", token, max_age=7 * 86400, httponly=False, samesite="lax")
    return resp


@router.get("/dev/users")
async def dev_list_users():
    """List all users in the system. DEV_MODE only. Useful for finding user_ids to impersonate."""
    if not _DEV_MODE:
        raise HTTPException(status_code=404)

    from finagent.storage.database import get_session as get_db_session
    from finagent.storage.models import User

    with get_db_session() as db:
        users = db.query(User).order_by(User.id).all()
        return JSONResponse({
            "status": "ok",
            "users": [
                {"id": u.id, "name": u.name, "email": u.email, "created_at": str(u.created_at)}
                for u in users
            ],
        })


@router.post("/dev/tax-reset")
async def dev_tax_reset(request: Request):
    """Clear all tax data for the current user. DEV_MODE only."""
    if not _DEV_MODE:
        raise HTTPException(status_code=404)

    from finagent.api.deps import get_user_id
    body = await request.json() if request.headers.get("content-type") == "application/json" else {}
    uid = get_user_id(request)
    if uid is None:
        uid = _get_dev_user_id()
    ay = body.get("assessment_year", "2026-27")

    from finagent.storage.database import get_session
    from finagent.storage.models import TaxFilingRecord, TaxDocumentRecord

    with get_session() as db:
        db.query(TaxDocumentRecord).filter(
            TaxDocumentRecord.user_id == uid,
            TaxDocumentRecord.assessment_year == ay,
        ).delete()
        db.query(TaxFilingRecord).filter(
            TaxFilingRecord.user_id == uid,
            TaxFilingRecord.assessment_year == ay,
        ).delete()
        db.commit()

    log.info(f"DEV_MODE: cleared tax data for user={uid} AY={ay}")
    return JSONResponse({"status": "ok", "assessment_year": ay})
