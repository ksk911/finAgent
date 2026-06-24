"""MCP tools: tax filing assistant — Arth's digital CA feature.

Seven tools that power the conversational tax filing experience:
- tax_filing_start: initiate a filing for an assessment year
- tax_parse_document: parse an uploaded document
- tax_update_filing: update the final reconciled tax filing with values
- tax_compute: run assembler + reconciler + optimizer
- tax_check_deductions: identify unused deduction space
- tax_generate_itr: generate ITR JSON for portal upload
- tax_get_source_data: retrieve raw parsed data from uploaded documents
- tax_confirm_section: mark an income/deduction section as verified by Arth

Tool bodies MUST NOT call any LLM. Returns deterministic data.

Validates: Requirements 1.1, 1.4, 5.1, 6.1, 8.1, 9.1
"""

import logging
from datetime import date
from pathlib import Path

from finagent.mcp_server.context import (
    CallContext,
    resolve_context_from_env,
    _make_error_response,
)
from finagent.mcp_server.server import mcp
from finagent.tax.engine.calculator import load_slabs

log = logging.getLogger("finagent.mcp_server.tools.tax_tools")


def _load_tax_config():
    """Load old regime tax config from JSON (single source of truth)."""
    from finagent.models.tax import TaxRegime
    return load_slabs(regime=TaxRegime.OLD)


def _get_age_from_filing(filing) -> int:
    """Get user's age from filing DOB. Returns 0 if unavailable."""
    try:
        dob = filing.personal_info.dob
        if dob:
            born = date.fromisoformat(dob)
            today = date.today()
            return today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    except (AttributeError, ValueError):
        pass
    return 0


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

VALID_INPUT_TYPES = (
    "salary",
    "interest",
    "dividend",
    "rent",
    "capital_gains",
    "deductions",
    "other_income",
    "crypto",
    "freelance",
    "winnings",
    "house_property",
    "tds",
)

REQUIRED_DOCUMENTS = [
    {"type": "form16", "name": "Form 16", "priority": 1, "mandatory": True,
     "description": "TDS certificate from your employer with salary breakup"},
    {"type": "bank_interest", "name": "Bank Interest Certificate", "priority": 2,
     "mandatory": False,
     "description": "Interest certificate from your bank (FD/savings)"},
    {"type": "mf_capital_gains", "name": "MF Capital Gains Statement", "priority": 3,
     "mandatory": False,
     "description": "Capital gains statement from CAMS/KFintech"},
    {"type": "stock_pnl", "name": "Stock P&L Statement", "priority": 4,
     "mandatory": False,
     "description": "Profit & loss statement from Zerodha/Groww/Angel"},
    {"type": "ais", "name": "AIS (Annual Information Statement)", "priority": 5,
     "mandatory": False,
     "description": "AIS JSON from incometax.gov.in — helps cross-verify all income"},
]

# Deduction limits — loaded from JSON config, age-aware
def _get_deduction_limits(filing=None):
    """Build deduction limits from JSON config, respecting age for 80D/80TTA."""
    config = _load_tax_config()
    limits = config["deduction_limits"]
    age = _get_age_from_filing(filing) if filing else 0
    is_senior = age >= 60

    return {
        "80C": {"limit": limits["80C"]["max"], "label": "Section 80C",
                "options": limits["80C"]["description"]},
        "80CCD_1B": {"limit": limits["80CCD_1B"]["max"], "label": "Section 80CCD(1B)",
                     "options": limits["80CCD_1B"]["description"]},
        "80D_self": {"limit": limits["80D"]["self_60_or_above"] if is_senior else limits["80D"]["self_below_60"],
                     "label": "Section 80D (self/family)",
                     "options": "Health insurance premium"},
        "80D_parents": {"limit": limits["80D"]["parents_60_or_above"] if is_senior else limits["80D"]["parents_below_60"],
                        "label": "Section 80D (parents)",
                        "options": "Parents' health insurance"},
        "80TTA": {"limit": limits["80TTB"]["max"] if is_senior else limits["80TTA"]["max"],
                  "label": "Section 80TTB" if is_senior else "Section 80TTA",
                  "options": limits["80TTB"]["description"] if is_senior else limits["80TTA"]["description"]},
        "24b": {"limit": limits["24b"]["max"], "label": "Section 24(b)",
                "options": limits["24b"]["description"]},
    }


# ---------------------------------------------------------------------------
# Tool 1: tax_filing_start
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Initiate a new tax filing for an assessment year. USE THIS TOOL WHEN "
        "the user says they want to file taxes, file ITR, or start their tax return. "
        "Returns the list of documents needed in priority order (Form 16 first, "
        "then bank certificates, CG statements, etc.). The agent should then "
        "conversationally ask for these documents one by one.\n\n"
        "DO NOT use this tool if a filing is already in progress — use tax_compute "
        "or tax_parse_document instead."
    )
)
def tax_filing_start(
    user_id: int,
    assessment_year: str = "2026-27",
) -> dict:
    """Start a new tax filing for the given assessment year.

    Parameters:
    - user_id: The user's ID (from profile context).
    - assessment_year: The assessment year (default "2026-27" for FY 2025-26).
    """
    # Authenticate
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("tax_filing_start auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    ctx.log.info("tax_filing_start: ay=%s", assessment_year)

    # Check for existing filing via storage layer
    try:
        from finagent.storage.tax_ops import get_tax_filing, save_tax_filing

        existing = get_tax_filing(ctx.user_id, assessment_year)
        if existing and existing.status != "draft":
            return {
                "agent_summary": (
                    f"You already have a filing in progress for AY {assessment_year} "
                    f"(status: {existing.status}). Continue uploading documents or "
                    f"run tax_compute when ready."
                ),
                "ui_data": {
                    "assessment_year": assessment_year,
                    "status": existing.status,
                    "documents_needed": REQUIRED_DOCUMENTS,
                },
                "ui_component": "tax_filing_status",
            }
    except (ImportError, NotImplementedError):
        # Storage layer not yet built — proceed with in-memory logic
        pass

    # Create a new filing
    from finagent.models.tax import TaxFiling

    filing = TaxFiling(
        user_id=ctx.user_id,
        assessment_year=assessment_year,
        status="draft",
    )

    # Persist if storage is available
    try:
        from finagent.storage.tax_ops import save_tax_filing
        save_tax_filing(filing)
    except (ImportError, NotImplementedError):
        pass

    ctx.log.info("tax_filing_start: created new filing for ay=%s", assessment_year)

    return {
        "agent_summary": (
            f"Started tax filing for AY {assessment_year} (FY 2025-26). "
            f"To complete your filing, I'll need your documents in this order:\n"
            f"1. Form 16 (mandatory) — your TDS certificate from employer\n"
            f"2. Bank interest certificates — for FD/savings interest\n"
            f"3. MF capital gains statement — from CAMS/KFintech\n"
            f"4. Stock P&L statement — from your broker\n"
            f"5. AIS JSON — from incometax.gov.in (helps verify everything)\n\n"
            f"Let's start with your Form 16. Do you have it ready to upload?"
        ),
        "ui_data": {
            "assessment_year": assessment_year,
            "financial_year": "2025-26",
            "status": "draft",
            "documents_needed": REQUIRED_DOCUMENTS,
        },
        "ui_component": "tax_filing_start",
    }


# ---------------------------------------------------------------------------
# Tool 2: tax_parse_document
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Parse an uploaded tax document and extract structured data. USE THIS TOOL "
        "WHEN the user uploads a file (Form 16 PDF, bank interest cert, MF capital "
        "gains statement, stock P&L, or AIS JSON). Auto-detects document type.\n\n"
        "If the PDF is password-protected, pass the password parameter. If parsing "
        "fails, suggest the user provide the data manually via tax_update_filing.\n\n"
        "After parsing, confirm the extracted data with the user before proceeding."
    )
)
def tax_parse_document(
    user_id: int,
    file_path: str,
    password: str | None = None,
    assessment_year: str = "2026-27",
) -> dict:
    """Parse an uploaded document and return extraction summary.

    Parameters:
    - user_id: The user's ID (from profile context).
    - file_path: Path to the uploaded file.
    - password: Optional password for protected PDFs.
    - assessment_year: The assessment year (default "2026-27").
    """
    # Authenticate
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("tax_parse_document auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    ctx.log.info(
        "tax_parse_document: file=%s, ay=%s, has_password=%s",
        file_path, assessment_year, password is not None,
    )

    path = Path(file_path)
    if not path.exists():
        return _make_error_response(
            "validation_error",
            f"File not found: {file_path}. Please upload the file first.",
        )

    # Use ConnectorRegistry to auto-detect and parse
    try:
        from finagent.connectors.base import ConnectorRegistry
        registry = ConnectorRegistry()

        # Register available connectors (graceful if not yet implemented)
        _register_connectors(registry)

        domain, parsed_objects = registry.parse(path, password=password or "")

    except ValueError:
        # No connector matched
        if password is None and path.suffix.lower() == ".pdf":
            return {
                "agent_summary": (
                    f"Could not parse {path.name}. This might be a password-protected "
                    f"PDF. Could you provide the password?"
                ),
                "ui_data": {
                    "file_name": path.name,
                    "status": "needs_password",
                    "assessment_year": assessment_year,
                },
                "ui_component": "tax_document_error",
            }
        return {
            "agent_summary": (
                f"Could not parse {path.name}. The format isn't recognized. "
                f"You can provide the data manually using tax_update_filing instead."
            ),
            "ui_data": {
                "file_name": path.name,
                "status": "parse_failed",
                "assessment_year": assessment_year,
            },
            "ui_component": "tax_document_error",
        }
    except Exception as exc:
        ctx.log.error("tax_parse_document: unexpected error: %s", exc)
        return _make_error_response(
            "tool_error",
            f"Failed to parse {path.name}. Please try again or provide data manually.",
        )

    # Build extraction summary
    extraction = _build_extraction_summary(domain, parsed_objects, path.name)

    # Persist document metadata if storage is available
    try:
        from finagent.storage.tax_ops import save_tax_document
        save_tax_document(
            user_id=ctx.user_id,
            ay=assessment_year,
            filename=path.name,
            doc_type=domain,
            extraction_result=extraction,
            confidence=extraction.get("confidence", 0.8),
        )
    except (ImportError, NotImplementedError):
        pass

    ctx.log.info("tax_parse_document: success — domain=%s, file=%s", domain, path.name)

    return {
        "agent_summary": extraction["summary_text"],
        "ui_data": {
            "file_name": path.name,
            "doc_type": domain,
            "status": "extracted",
            "assessment_year": assessment_year,
            "extraction": extraction,
        },
        "ui_component": "tax_document_parsed",
    }


# ---------------------------------------------------------------------------
# Tool 3: tax_update_filing
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Update the final reconciled tax filing with specific values. USE THIS TOOL "
        "WHEN:\n"
        "- The user provides numbers verbally ('my FD interest was 38K')\n"
        "- You are applying reconciled data after comparing Form 16 and AIS\n"
        "- The user confirms a discrepancy should be added to the filing\n\n"
        "input_type must be one of: salary, interest, dividend, rent, capital_gains, "
        "deductions, other_income, crypto, freelance, winnings, house_property, tds.\n\n"
        "values is a dict with the relevant amounts. Examples:\n"
        '- salary: {"gross_salary": 1800000, "hra_exemption": 240000, "professional_tax": 2400}\n'
        '- interest: {"savings_interest": 12400, "fd_interest": 38000, "p2p_interest": 20000, '
        '"bond_interest": 15000, "rd_interest": 5000, "epf_interest": 8000, "refund_interest": 1200}\n'
        '- dividend: {"total": 8200}\n'
        '- rent: {"monthly_rent": 25000}\n'
        '- capital_gains: {"equity_ltcg": 120000, "equity_stcg": 45000, "mf_ltcg": 80000, '
        '"mf_stcg": 30000, "debt_stcg": 10000, "debt_ltcg": 25000, "property_ltcg": 500000, '
        '"gold_sale": 200000, "gold_cost": 150000, "rsu_sale": 300000, "rsu_cost": 200000, '
        '"fno_profit": -50000, "fno_turnover": 1000000}\n'
        '- deductions: {"ppf": 50000, "elss": 100000, "nps": 50000, "employer_nps": 200000, '
        '"epf": 121200, "life_insurance": 25000, "tuition_fees": 50000, "home_loan_principal": 100000, '
        '"education_loan_interest": 80000, "donations_100_pct": 10000, "health_insurance_self": 25000, '
        '"health_insurance_parents": 30000}\n'
        '- other_income: {"other": 50000}\n'
        '- crypto: {"sale_value": 500000, "cost": 300000}\n'
        '- freelance: {"gross_receipts": 600000, "expenses": 100000}\n'
        '- winnings: {"total": 50000}\n'
        '- house_property: {"property_type": "let_out", "annual_rent": 360000, '
        '"municipal_tax": 12000, "loan_interest": 200000}\n'
        '- tds: {"tds_salary": 180000, "tds_non_salary": 4500, "tcs": 2000, '
        '"advance_tax": 10000, "self_assessment_tax": 5000}\n\n'
        "ROUTING GUIDE — use the correct input_type:\n"
        "- P2P/peer-to-peer lending interest → interest (p2p_interest)\n"
        "- FD/RD/savings/bond/EPF/IT refund interest → interest\n"
        "- Stock/MF dividends → dividend\n"
        "- Gifts > ₹50K, family pension, misc → other_income\n"
        "- Equity/MF/debt/property/gold/RSU/F&O gains → capital_gains\n"
        "- Bitcoin/crypto/NFT → crypto\n"
        "- Consulting/freelance/side gig → freelance\n"
        "- Lottery/gaming/betting → winnings"
    )
)
def tax_update_filing(
    user_id: int,
    input_type: str,
    values: dict,
    assessment_year: str = "2026-27",
) -> dict:
    """Accept manually entered values for the tax filing.

    Parameters:
    - user_id: The user's ID (from profile context).
    - input_type: One of "salary", "interest", "dividend", "rent", "capital_gains",
      "deductions", "other_income", "crypto", "freelance", "winnings",
      "house_property", "tds".
    - values: Dict of field names to amounts.
    - assessment_year: The assessment year (default "2026-27").
    """
    # Authenticate
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("tax_update_filing auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    ctx.log.info("tax_update_filing: type=%s, ay=%s", input_type, assessment_year)

    # Validate input_type
    if input_type not in VALID_INPUT_TYPES:
        return _make_error_response(
            "validation_error",
            f"Invalid input_type '{input_type}'. "
            f"Must be one of: {', '.join(VALID_INPUT_TYPES)}",
        )

    if not values or not isinstance(values, dict):
        return _make_error_response(
            "validation_error",
            "values must be a non-empty dict with field names and amounts.",
        )

    # Persist manual input if storage is available
    try:
        from finagent.storage.tax_ops import get_tax_filing, save_tax_filing
        filing = get_tax_filing(ctx.user_id, assessment_year)
        if filing:
            _apply_manual_input(filing, input_type, values)
            # Unconfirm affected section(s) since data changed
            _unconfirm_for_input_type(filing, input_type)
            save_tax_filing(filing)
    except (ImportError, NotImplementedError):
        pass

    # Build confirmation
    formatted_values = ", ".join(
        f"{k}: ₹{v:,.0f}" if isinstance(v, (int, float)) else f"{k}: {v}"
        for k, v in values.items()
    )

    return {
        "agent_summary": (
            f"Recorded your {input_type} data: {formatted_values}. "
            f"This will be included in your tax computation."
        ),
        "ui_data": {
            "assessment_year": assessment_year,
            "input_type": input_type,
            "values": values,
            "status": "accepted",
        },
        "ui_component": "tax_update_filing_accepted",
    }


# ---------------------------------------------------------------------------
# Tool 4: tax_compute
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Run full tax computation: assembles all documents and manual inputs, "
        "reconciles across sources, computes tax under both regimes, and returns "
        "a side-by-side regime comparison with recommendation.\n\n"
        "USE THIS TOOL WHEN the user has provided their documents and says "
        "'compute my tax', 'which regime is better', 'how much tax do I owe', "
        "or 'I'm done uploading'.\n\n"
        "Returns: regime comparison (old vs new), recommendation with savings, "
        "reconciliation issues, and ITR form selection.\n\n"
        "DO NOT call this until at least Form 16 has been parsed or salary data "
        "entered manually."
    )
)
def tax_compute(
    user_id: int,
    assessment_year: str = "2026-27",
) -> dict:
    """Run assembler + reconciler + optimizer, return regime comparison.

    Parameters:
    - user_id: The user's ID (from profile context).
    - assessment_year: The assessment year (default "2026-27").
    """
    # Authenticate
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("tax_compute auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    ctx.log.info("tax_compute: ay=%s", assessment_year)

    # Load existing filing
    filing = None
    try:
        from finagent.storage.tax_ops import get_tax_filing
        filing = get_tax_filing(ctx.user_id, assessment_year)
    except (ImportError, NotImplementedError):
        pass

    if filing is None:
        return _make_error_response(
            "validation_error",
            f"No tax filing found for AY {assessment_year}. "
            f"Please start a filing first with tax_filing_start.",
        )

    # Step 1: Run assembler (merges parsed docs + manual inputs)
    try:
        from finagent.tax.assembler import assemble
        from finagent.storage.tax_ops import list_tax_documents
        documents = list_tax_documents(ctx.user_id, assessment_year)
        filing = assemble(user_id=ctx.user_id, parsed_documents=documents)
    except (ImportError, NotImplementedError):
        ctx.log.info("tax_compute: assembler not available, using existing filing")

    # Step 1b: Populate advance tax / self-assessment tax from AIS (if available)
    try:
        from finagent.storage.tax_ops import list_tax_documents
        documents = list_tax_documents(ctx.user_id, assessment_year)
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
    except (ImportError, Exception) as exc:
        ctx.log.info("tax_compute: AIS advance tax lookup skipped: %s", exc)

    # Step 2: Run reconciler
    issues = []
    try:
        from finagent.tax.reconciler import reconcile
        issues = reconcile(filing)
    except (ImportError, NotImplementedError):
        ctx.log.info("tax_compute: reconciler not available, skipping")

    # Step 3: Run regime optimizer
    reason = "Regime comparison not available yet."
    try:
        from finagent.tax.regime_optimizer import compare_regimes
        from finagent.tax.regime_optimizer import get_recommendation_reason
        filing = compare_regimes(filing)
        reason = get_recommendation_reason(filing)
    except (ImportError, NotImplementedError):
        ctx.log.info("tax_compute: regime_optimizer not available")
    except Exception as exc:
        ctx.log.error("tax_compute: regime_optimizer failed: %s", exc)
        reason = "Could not compute regime comparison."

    # Step 4: Determine ITR form
    filing.determine_itr_form()

    # Step 5: Persist updated filing
    try:
        from finagent.storage.tax_ops import save_tax_filing
        filing.status = "computed"
        save_tax_filing(filing)
    except (ImportError, NotImplementedError):
        pass

    # Build response
    regime_comparison = _build_regime_comparison(filing)
    issues_formatted = _format_issues(issues)

    # Agent summary
    summary_parts = []
    if filing.recommended_regime:
        savings = filing.savings_from_recommendation
        summary_parts.append(
            f"Recommended: {filing.recommended_regime.value.upper()} regime "
            f"(saves ₹{savings:,.0f}). {reason}"
        )
    summary_parts.append(f"ITR form: {filing.itr_form.value}.")
    summary_parts.append(
        "Note: 'TDS Already Paid' is from Form 16 + AIS. "
        "'Advance Tax' and 'Self-Assessment Tax' are from AIS. "
        "Balance payable = total tax - TDS - advance tax - self-assessment tax. "
        "Negative balance = refund due."
    )

    if issues:
        errors = [i for i in issues if hasattr(i, "severity")
                  and i.severity.value == "error"]
        warnings = [i for i in issues if hasattr(i, "severity")
                    and i.severity.value == "warning"]
        if errors:
            summary_parts.append(
                f"⚠️ {len(errors)} error(s) must be resolved before filing."
            )
        if warnings:
            summary_parts.append(f"📋 {len(warnings)} warning(s) to review.")

    summary_parts.append(
        "\n⚠️ This is a computation tool, not professional tax advice. "
        "For complex cases (NRI, business income, disputes), consult a CA."
    )

    ctx.log.info("tax_compute: complete — regime=%s, itr_form=%s",
                 filing.recommended_regime, filing.itr_form)

    return {
        "agent_summary": " ".join(summary_parts),
        "ui_data": {
            "assessment_year": assessment_year,
            "regime_comparison": regime_comparison,
            "recommended_regime": (
                filing.recommended_regime.value
                if filing.recommended_regime else None
            ),
            "savings": filing.savings_from_recommendation,
            "reason": reason,
            "itr_form": filing.itr_form.value,
            "issues": issues_formatted,
            "status": "computed",
        },
        "ui_component": "tax_regime_comparison",
    }


# ---------------------------------------------------------------------------
# Tool 5: tax_check_deductions
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Analyze the user's deductions and identify unused space with potential "
        "tax savings. USE THIS TOOL WHEN the user asks 'how can I save more tax', "
        "'what deductions am I missing', 'should I invest more in 80C', or "
        "'optimize my deductions'.\n\n"
        "Returns per-section analysis showing current usage vs limit, gap, "
        "potential savings at marginal rate, and specific suggestions.\n\n"
        "Only suggests deductions relevant to the recommended regime."
    )
)
def tax_check_deductions(
    user_id: int,
    assessment_year: str = "2026-27",
) -> dict:
    """Identify unused deduction space and potential savings.

    Parameters:
    - user_id: The user's ID (from profile context).
    - assessment_year: The assessment year (default "2026-27").
    """
    # Authenticate
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("tax_check_deductions auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    ctx.log.info("tax_check_deductions: ay=%s", assessment_year)

    # Load filing
    filing = None
    try:
        from finagent.storage.tax_ops import get_tax_filing
        filing = get_tax_filing(ctx.user_id, assessment_year)
    except (ImportError, NotImplementedError):
        pass

    if filing is None:
        return _make_error_response(
            "validation_error",
            f"No tax filing found for AY {assessment_year}. "
            f"Please start a filing and upload documents first.",
        )

    # Check if new regime is recommended
    is_new_regime = (
        filing.recommended_regime is not None
        and filing.recommended_regime.value == "new"
    )

    deductions = filing.deductions
    DEDUCTION_LIMITS = _get_deduction_limits(filing)
    opportunities = []

    # Section 80C
    current_80c = deductions.sec_80c_total
    limit_80c = DEDUCTION_LIMITS["80C"]["limit"]
    if current_80c < limit_80c:
        gap = limit_80c - current_80c
        opportunities.append({
            "section": "80C",
            "label": DEDUCTION_LIMITS["80C"]["label"],
            "current": current_80c,
            "limit": limit_80c,
            "gap": gap,
            "options": DEDUCTION_LIMITS["80C"]["options"],
            "suggestion": f"₹{gap:,.0f} more in PPF/ELSS maxes your 80C",
        })

    # Section 80CCD(1B) — NPS
    current_nps = deductions.nps_additional
    limit_nps = DEDUCTION_LIMITS["80CCD_1B"]["limit"]
    if current_nps < limit_nps:
        gap = limit_nps - current_nps
        opportunities.append({
            "section": "80CCD(1B)",
            "label": DEDUCTION_LIMITS["80CCD_1B"]["label"],
            "current": current_nps,
            "limit": limit_nps,
            "gap": gap,
            "options": DEDUCTION_LIMITS["80CCD_1B"]["options"],
            "suggestion": f"₹{gap:,.0f} in NPS — additional beyond 80C",
        })

    # Section 80D — self
    current_80d_self = deductions.self_premium
    limit_80d_self = DEDUCTION_LIMITS["80D_self"]["limit"]
    if current_80d_self < limit_80d_self:
        gap = limit_80d_self - current_80d_self
        opportunities.append({
            "section": "80D (self)",
            "label": DEDUCTION_LIMITS["80D_self"]["label"],
            "current": current_80d_self,
            "limit": limit_80d_self,
            "gap": gap,
            "options": DEDUCTION_LIMITS["80D_self"]["options"],
            "suggestion": f"Health insurance — ₹{gap:,.0f} unused",
        })

    # Section 80D — parents
    current_80d_parents = deductions.parents_premium
    limit_80d_parents = DEDUCTION_LIMITS["80D_parents"]["limit"]
    if current_80d_parents < limit_80d_parents:
        gap = limit_80d_parents - current_80d_parents
        opportunities.append({
            "section": "80D (parents)",
            "label": DEDUCTION_LIMITS["80D_parents"]["label"],
            "current": current_80d_parents,
            "limit": limit_80d_parents,
            "gap": gap,
            "options": DEDUCTION_LIMITS["80D_parents"]["options"],
            "suggestion": f"Parents' health insurance — ₹{gap:,.0f} available",
        })

    # Section 80TTA
    current_80tta = deductions.savings_interest_deduction
    limit_80tta = DEDUCTION_LIMITS["80TTA"]["limit"]
    if current_80tta < limit_80tta and filing.interest_income.savings_interest > 0:
        gap = min(limit_80tta - current_80tta, filing.interest_income.savings_interest)
        opportunities.append({
            "section": "80TTA",
            "label": DEDUCTION_LIMITS["80TTA"]["label"],
            "current": current_80tta,
            "limit": limit_80tta,
            "gap": gap,
            "options": DEDUCTION_LIMITS["80TTA"]["options"],
            "suggestion": f"Savings interest deduction of ₹{gap:,.0f}",
        })

    # Section 24(b) — home loan interest (only if they have some)
    current_24b = deductions.home_loan_interest
    limit_24b = DEDUCTION_LIMITS["24b"]["limit"]
    if current_24b > 0 and current_24b < limit_24b:
        gap = limit_24b - current_24b
        opportunities.append({
            "section": "24(b)",
            "label": DEDUCTION_LIMITS["24b"]["label"],
            "current": current_24b,
            "limit": limit_24b,
            "gap": gap,
            "options": DEDUCTION_LIMITS["24b"]["options"],
            "suggestion": f"Home loan interest — ₹{gap:,.0f} more deductible",
        })

    # Calculate potential savings at marginal rate
    marginal_rate = _estimate_marginal_rate(filing)
    total_gap = sum(o["gap"] for o in opportunities)
    potential_savings = total_gap * marginal_rate

    for opp in opportunities:
        opp["potential_savings"] = round(opp["gap"] * marginal_rate)

    # Build agent summary
    if not opportunities:
        summary = (
            f"You've maximized all available deductions for AY {assessment_year}. "
            f"No further optimization possible under the old regime."
        )
    elif is_new_regime:
        summary = (
            f"Under the new regime (recommended for you), most Chapter VI-A "
            f"deductions don't reduce your tax. If you switch to old regime:\n"
        )
        for opp in opportunities[:3]:
            summary += (
                f"• {opp['section']}: ₹{opp['gap']:,.0f} gap "
                f"→ saves ~₹{opp['potential_savings']:,.0f}\n"
            )
        summary += (
            f"\nTotal potential: ₹{potential_savings:,.0f}. "
            f"Compare with regime switch cost before investing."
        )
    else:
        summary = f"Found {len(opportunities)} optimization opportunities:\n"
        for opp in opportunities[:4]:
            summary += (
                f"• {opp['section']}: {opp['suggestion']} "
                f"→ saves ~₹{opp['potential_savings']:,.0f}\n"
            )
        summary += (
            f"\nTotal potential savings: ₹{potential_savings:,.0f} "
            f"(at {marginal_rate*100:.0f}% marginal rate)."
        )

    ctx.log.info("tax_check_deductions: %d opportunities, ₹%.0f potential",
                 len(opportunities), potential_savings)

    return {
        "agent_summary": summary,
        "ui_data": {
            "assessment_year": assessment_year,
            "opportunities": opportunities,
            "total_gap": total_gap,
            "potential_savings": round(potential_savings),
            "marginal_rate": marginal_rate,
            "is_new_regime_recommended": is_new_regime,
        },
        "ui_component": "tax_deduction_optimizer",
    }


# ---------------------------------------------------------------------------
# Tool 6: tax_generate_itr
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Generate the ITR JSON file for upload to incometax.gov.in. USE THIS TOOL "
        "WHEN the user says 'generate my ITR', 'download the JSON', or confirms "
        "they are ready to file.\n\n"
        "Runs validation first. If errors exist, reports what needs fixing. "
        "If clean, generates ITR-1 or ITR-2 JSON and provides a download link.\n\n"
        "DO NOT call this until tax_compute has been run successfully."
    )
)
def tax_generate_itr(
    user_id: int,
    assessment_year: str = "2026-27",
) -> dict:
    """Generate ITR JSON if validation passes, return download link.

    Parameters:
    - user_id: The user's ID (from profile context).
    - assessment_year: The assessment year (default "2026-27").
    """
    # Authenticate
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("tax_generate_itr auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    ctx.log.info("tax_generate_itr: ay=%s", assessment_year)

    # Load filing
    filing = None
    try:
        from finagent.storage.tax_ops import get_tax_filing
        filing = get_tax_filing(ctx.user_id, assessment_year)
    except (ImportError, NotImplementedError):
        pass

    if filing is None:
        return _make_error_response(
            "validation_error",
            f"No tax filing found for AY {assessment_year}. "
            f"Please complete tax_compute first.",
        )

    if filing.status not in ("computed", "validated", "exported"):
        return _make_error_response(
            "validation_error",
            f"Filing status is '{filing.status}'. "
            f"Please run tax_compute first.",
        )

    # Gate: all non-zero income/deduction sections must be verified
    unconfirmed = filing.get_unconfirmed_sections()
    if unconfirmed:
        return _make_error_response(
            "validation_error",
            f"Cannot generate ITR — {len(unconfirmed)} section(s) not yet verified: "
            f"{', '.join(unconfirmed)}. "
            f"Use tax_confirm_section to verify each section with the user first.",
        )

    # Step 1: Run validation
    validation_errors: list[str] = []
    validation_warnings: list[str] = []
    from finagent.tax.engine.validator import validate_filing, validate_itr_json

    validation_errors, validation_warnings = validate_filing(filing)

    # Block if errors exist
    if validation_errors:
        ctx.log.info("tax_generate_itr: blocked — %d errors", len(validation_errors))
        return {
            "agent_summary": (
                f"Cannot generate ITR — {len(validation_errors)} validation "
                f"error(s) must be resolved:\n"
                + "\n".join(f"• {e}" for e in validation_errors)
            ),
            "ui_data": {
                "assessment_year": assessment_year,
                "status": "validation_failed",
                "errors": validation_errors,
                "warnings": validation_warnings,
            },
            "ui_component": "tax_validation_errors",
        }

    # Step 2: Generate ITR JSON
    itr_json = None
    if filing.itr_form is None:
        # Auto-determine if not yet set
        filing.determine_itr_form()
    itr_form = filing.itr_form.value

    try:
        if filing.itr_form.value == "ITR-1":
            from finagent.tax.engine.itr1_builder import build_itr1_json
            itr_json = build_itr1_json(filing)
        else:
            from finagent.tax.engine.itr2_builder import build_itr2_json
            itr_json = build_itr2_json(filing)
    except (ImportError, NotImplementedError):
        ctx.log.info("tax_generate_itr: ITR builder not available yet")
        itr_json = {
            "status": "builder_not_implemented",
            "message": f"{itr_form} builder available in Phase 3b.",
            "assessment_year": assessment_year,
            "itr_form": itr_form,
        }
    except Exception as exc:
        ctx.log.error("tax_generate_itr: builder failed: %s", exc)
        return _make_error_response(
            "tool_error",
            f"Failed to generate {itr_form} JSON: {str(exc)}",
        )

    # Step 3: Schema validation (CBDT JSON Schema check)
    schema_errors, schema_warnings = validate_itr_json(itr_json, itr_form)
    if schema_errors:
        ctx.log.error(
            "ITR_SCHEMA_FAILURE user=%s ay=%s form=%s error_count=%d first_error=%s",
            ctx.user_id, assessment_year, itr_form,
            len(schema_errors), schema_errors[0][:150] if schema_errors else "",
        )
        # Persist the failure so we can query it from the DB
        try:
            from finagent.storage.tax_ops import save_tax_filing
            filing.validation_errors = schema_errors[:20]
            filing.validation_warnings = schema_warnings[:10]
            save_tax_filing(filing)
        except Exception:
            pass

        return {
            "agent_summary": (
                f"⚠️ Generated {itr_form} JSON has {len(schema_errors)} schema error(s) "
                f"that would cause portal rejection:\n"
                + "\n".join(f"• {e}" for e in schema_errors[:10])
                + ("\n..." if len(schema_errors) > 10 else "")
                + "\n\nThis is a system issue, not something you did wrong. "
                f"Our team has been notified and will fix this shortly."
                + "\n\nTo attempt a fix: review the errors above. Most schema failures "
                f"come from missing personal info fields (PAN, address, bank details) "
                f"or income fields that weren't populated. Check if the user's data "
                f"is complete and call tax_update_filing if anything is missing."
            ),
            "ui_data": {
                "assessment_year": assessment_year,
                "status": "schema_validation_failed",
                "errors": schema_errors[:20],
                "warnings": schema_warnings[:10],
            },
            "ui_component": "tax_validation_errors",
        }

    # Step 4: CBDT e-Filing business rules validation
    from finagent.tax.engine.validator import validate_cbdt_rules
    cbdt_errors, cbdt_warnings = validate_cbdt_rules(itr_json, itr_form)
    if cbdt_errors:
        ctx.log.error(
            "ITR_CBDT_FAILURE user=%s ay=%s form=%s error_count=%d first_error=%s",
            ctx.user_id, assessment_year, itr_form,
            len(cbdt_errors), cbdt_errors[0][:150] if cbdt_errors else "",
        )
        try:
            from finagent.storage.tax_ops import save_tax_filing
            filing.validation_errors = cbdt_errors[:20]
            filing.validation_warnings = cbdt_warnings[:10]
            save_tax_filing(filing)
        except Exception:
            pass

        return {
            "agent_summary": (
                f"⚠️ Generated {itr_form} JSON fails {len(cbdt_errors)} CBDT portal "
                f"validation rule(s) — the tax portal would reject this upload:\n"
                + "\n".join(f"• {e}" for e in cbdt_errors[:10])
                + ("\n..." if len(cbdt_errors) > 10 else "")
                + "\n\nThese are arithmetic or limit violations in the generated JSON. "
                f"Review the filing data and fix any inconsistencies via tax_update_filing."
            ),
            "ui_data": {
                "assessment_year": assessment_year,
                "status": "cbdt_validation_failed",
                "errors": cbdt_errors[:20],
                "warnings": cbdt_warnings[:10],
            },
            "ui_component": "tax_validation_errors",
        }

    # Step 5: Persist and update status
    all_warnings = validation_warnings + schema_warnings + cbdt_warnings
    try:
        from finagent.storage.tax_ops import save_tax_filing
        filing.itr_json = itr_json
        filing.status = "exported"
        filing.validation_warnings = all_warnings
        save_tax_filing(filing)
    except (ImportError, NotImplementedError):
        pass

    download_path = f"/tax/itr-json/{assessment_year}"
    ctx.log.info("tax_generate_itr: success — form=%s", itr_form)

    return {
        "agent_summary": (
            f"✅ {itr_form} JSON generated for AY {assessment_year}!\n\n"
            f"To file your return:\n"
            f"1. Go to incometax.gov.in → Login\n"
            f"2. e-File → Income Tax Returns → File Now\n"
            f"3. Select AY {assessment_year}, {itr_form}, Upload JSON\n"
            f"4. Upload the downloaded JSON file\n"
            f"5. Verify with Aadhaar OTP or DSC\n\n"
            + (f"⚠️ {len(all_warnings)} warning(s) to review."
               if all_warnings else "No warnings — you're good to go!")
            + "\n\n⚠️ This is a computation tool, not professional tax advice. "
            f"For complex cases, consult a CA."
        ),
        "ui_data": {
            "assessment_year": assessment_year,
            "itr_form": itr_form,
            "status": "exported",
            "download_path": download_path,
            "warnings": all_warnings,
            "filing_instructions": [
                "Go to incometax.gov.in and login",
                "Navigate to e-File → Income Tax Returns → File Now",
                f"Select AY {assessment_year} and {itr_form}",
                "Choose 'Upload JSON' as filing method",
                "Upload the downloaded JSON file",
                "Verify and submit with Aadhaar OTP or DSC",
            ],
        },
        "ui_component": "tax_itr_download",
    }


# ---------------------------------------------------------------------------
# Tool 7: tax_get_source_data
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Retrieve the raw parsed data from ALL uploaded tax documents — "
        "Form 16, AIS, and 'other' documents (bank statements, broker P&L, "
        "interest certificates, etc. uploaded as PDF/XLSX/CSV).\n\n"
        "USE THIS TOOL WHEN the user says they have already uploaded their tax "
        "documents via the Tax tab UI and wants you to review, reconcile, or "
        "analyze them.\n\n"
        "Returns:\n"
        "- form16: salary/deductions/TDS from Form 16 PDF\n"
        "- ais: interest, dividends, capital gains, TDS from AIS JSON\n"
        "- other: list of {id, filename, uploaded_at, parsed} for all generic "
        "documents — parsed contains raw text, tables, and sheet data\n\n"
        "After calling this tool, review all sources and identify income items. "
        "For 'other' docs, read the parsed.text and parsed.tables/sheets to "
        "find interest income, capital gains, dividends, rent, etc. Then update "
        "the filing via tax_update_filing.\n\n"
        "DO NOT ask the user to re-upload documents in chat — use this instead."
    )
)
def tax_get_source_data(
    user_id: int,
    assessment_year: str = "2026-27",
) -> dict:
    """Retrieve raw Form 16 and AIS extraction data for reconciliation.

    Parameters:
    - user_id: The user's ID (from profile context).
    - assessment_year: The assessment year (default "2026-27").
    """
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("tax_get_source_data auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    ctx.log.info("tax_get_source_data: ay=%s", assessment_year)

    try:
        from finagent.storage.tax_ops import list_tax_documents
        documents = list_tax_documents(ctx.user_id, assessment_year)
    except (ImportError, NotImplementedError):
        return _make_error_response(
            "tool_error", "Storage layer not available."
        )

    form16_data = None
    ais_data = None
    form16_filename = None
    ais_filename = None
    other_docs = []

    # Get most recent of each type
    for doc in sorted(documents, key=lambda d: d.get("uploaded_at", ""), reverse=True):
        if doc["doc_type"] == "form16" and form16_data is None:
            form16_data = doc.get("extraction_json")
            form16_filename = doc.get("filename")
        elif doc["doc_type"] == "ais" and ais_data is None:
            ais_data = doc.get("extraction_json")
            ais_filename = doc.get("filename")
        elif doc["doc_type"] == "other":
            other_docs.append({
                "id": doc["id"],
                "filename": doc["filename"],
                "uploaded_at": doc.get("uploaded_at"),
                "parsed": doc.get("extraction_json"),
            })

    if not form16_data and not ais_data and not other_docs:
        return _make_error_response(
            "validation_error",
            f"No documents found for AY {assessment_year}. "
            f"Ask the user to upload them from the Tax tab first."
        )

    # Build a structured summary for the agent
    summary_parts = []
    if form16_data:
        summary_parts.append(f"Form 16 ({form16_filename}): available.")
    else:
        summary_parts.append("Form 16: NOT uploaded.")
    if ais_data:
        summary_parts.append(f"AIS ({ais_filename}): available.")
    else:
        summary_parts.append("AIS: NOT uploaded.")
    if other_docs:
        filenames = [d["filename"] for d in other_docs]
        summary_parts.append(f"Other docs ({len(other_docs)}): {', '.join(filenames)}.")

    ctx.log.info(
        "tax_get_source_data: form16=%s, ais=%s, other=%d",
        "yes" if form16_data else "no",
        "yes" if ais_data else "no",
        len(other_docs),
    )

    return {
        "agent_summary": " ".join(summary_parts),
        "form16": form16_data,
        "ais": ais_data,
        "other": other_docs,
        "documents_found": {
            "form16": form16_data is not None,
            "ais": ais_data is not None,
            "other_count": len(other_docs),
        },
    }


# ---------------------------------------------------------------------------
# Tool 8: tax_confirm_section
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Mark an income or deduction section as verified after reviewing it with "
        "the user. USE THIS TOOL WHEN you have finished verifying a tax filing "
        "section (salary, interest, capital gains, etc.) and are satisfied that "
        "all values are correct.\n\n"
        "BEFORE calling this tool, you MUST have:\n"
        "1. Reviewed the section data with the user\n"
        "2. Cross-checked against source documents (Form 16, AIS, etc.)\n"
        "3. Resolved any discrepancies through conversation\n"
        "4. Prepared a judgement for EVERY non-zero field in the section\n\n"
        "section must be one of: salary, interest, capgains, house, dividends, "
        "crypto, freelance, winnings, deductions, tds.\n\n"
        "judgements is a list of dicts, one per non-zero field:\n"
        "  - field: field name (e.g. 'gross_salary', 'fd_interest')\n"
        "  - verdict: 'matches_source' | 'user_confirmed' | 'calculated' | 'flagged'\n"
        "  - source: 'form_16' | 'ais' | 'bank_cert' | 'cg_statement' | "
        "'broker_pnl' | 'user_verbal' | 'derived'\n"
        "  - note: explanation (REQUIRED for 'flagged' and 'calculated' verdicts)\n\n"
        "summary is a one-line summary of the verification outcome.\n\n"
        "Example:\n"
        '  section="salary"\n'
        '  judgements=[{"field": "gross_salary", "verdict": "matches_source", '
        '"source": "form_16"}, {"field": "hra_exemption", "verdict": "calculated", '
        '"source": "form_16", "note": "min(actual HRA ₹4.8L, rent-10% basic, '
        '50% basic) = ₹2.4L"}]\n'
        '  summary="Salary verified against Form 16. HRA exemption recalculated '
        'and matches employer computation."\n\n'
        "The backend validates that all non-zero fields have a judgement entry. "
        "If any are missing, the tool will return an error listing the missing fields."
    )
)
def tax_confirm_section(
    user_id: int,
    section: str,
    judgements: list[dict],
    summary: str,
    assessment_year: str = "2026-27",
) -> dict:
    """Mark a tax filing section as verified by Arth.

    Parameters:
    - user_id: The user's ID (from profile context).
    - section: Section ID — one of: salary, interest, capgains, house,
      dividends, crypto, freelance, winnings, deductions, tds.
    - judgements: List of field judgements (see tool description for format).
    - summary: One-line summary of the verification outcome.
    - assessment_year: The assessment year (default "2026-27").
    """
    from datetime import datetime, timezone
    from finagent.models.tax import (
        CONFIRMABLE_SECTIONS,
        VALID_VERDICTS,
        VALID_SOURCES,
        FieldJudgement,
        SectionConfirmation,
        get_non_zero_fields_for_section,
    )

    # Authenticate
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("tax_confirm_section auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    ctx.log.info("tax_confirm_section: section=%s, ay=%s", section, assessment_year)

    # Validate section ID
    if section not in CONFIRMABLE_SECTIONS:
        return _make_error_response(
            "validation_error",
            f"Invalid section '{section}'. "
            f"Must be one of: {', '.join(CONFIRMABLE_SECTIONS)}",
        )

    # Validate summary
    if not summary or not summary.strip():
        return _make_error_response(
            "validation_error",
            "summary is required — provide a one-line description of the verification outcome.",
        )

    # Validate judgements format
    if not judgements or not isinstance(judgements, list):
        return _make_error_response(
            "validation_error",
            "judgements must be a non-empty list of field judgement dicts.",
        )

    parsed_judgements: list[FieldJudgement] = []
    for i, j in enumerate(judgements):
        if not isinstance(j, dict):
            return _make_error_response(
                "validation_error",
                f"judgements[{i}] must be a dict with keys: field, verdict, source, note.",
            )
        if "field" not in j or "verdict" not in j:
            return _make_error_response(
                "validation_error",
                f"judgements[{i}] missing required key 'field' or 'verdict'.",
            )
        verdict = j["verdict"]
        if verdict not in VALID_VERDICTS:
            return _make_error_response(
                "validation_error",
                f"judgements[{i}].verdict '{verdict}' invalid. "
                f"Must be one of: {', '.join(VALID_VERDICTS)}",
            )
        source = j.get("source", "")
        if source and source not in VALID_SOURCES:
            return _make_error_response(
                "validation_error",
                f"judgements[{i}].source '{source}' invalid. "
                f"Must be one of: {', '.join(VALID_SOURCES)}",
            )
        note = j.get("note", "")
        if verdict in ("flagged", "calculated") and not note.strip():
            return _make_error_response(
                "validation_error",
                f"judgements[{i}]: verdict '{verdict}' requires a non-empty note "
                f"explaining the reasoning.",
            )
        parsed_judgements.append(FieldJudgement(
            field=j["field"],
            verdict=verdict,
            source=source,
            note=note,
        ))

    # Load filing
    try:
        from finagent.storage.tax_ops import get_tax_filing, save_tax_filing
        filing = get_tax_filing(ctx.user_id, assessment_year)
    except (ImportError, NotImplementedError):
        return _make_error_response(
            "tool_error",
            "Storage module not available.",
        )

    if filing is None:
        return _make_error_response(
            "validation_error",
            f"No tax filing found for AY {assessment_year}. "
            f"Start a filing with tax_filing_start first.",
        )

    # Validate coverage: every non-zero field must have a judgement
    required_fields = get_non_zero_fields_for_section(filing, section)
    judged_fields = {j.field for j in parsed_judgements}
    missing_fields = [f for f in required_fields if f not in judged_fields]

    if missing_fields:
        return _make_error_response(
            "validation_error",
            f"Missing judgements for non-zero fields: {', '.join(missing_fields)}. "
            f"Every non-zero field in the '{section}' section must have a judgement entry.",
        )

    # Create confirmation and save
    confirmation = SectionConfirmation(
        section=section,
        confirmed_at=datetime.now(timezone.utc).isoformat(),
        judgements=parsed_judgements,
        summary=summary.strip(),
    )

    filing.section_confirmations[section] = confirmation
    save_tax_filing(filing)

    # Report status
    total_sections = len(filing.get_non_zero_sections())
    confirmed_count = len(filing.section_confirmations)
    remaining = filing.get_unconfirmed_sections()

    ctx.log.info(
        "tax_confirm_section: confirmed %s (%d/%d sections done)",
        section, confirmed_count, total_sections,
    )

    return {
        "agent_summary": (
            f"✅ Section '{section}' confirmed.\n\n"
            f"Summary: {summary.strip()}\n\n"
            f"Progress: {confirmed_count}/{total_sections} sections verified.\n"
            + (f"Remaining: {', '.join(remaining)}." if remaining else
               "🎉 All sections verified! Ready for tax computation and ITR generation.")
        ),
        "ui_data": {
            "assessment_year": assessment_year,
            "section": section,
            "status": "confirmed",
            "confirmed_at": confirmation.confirmed_at,
            "judgement_count": len(parsed_judgements),
            "summary": summary.strip(),
            "progress": {
                "confirmed": confirmed_count,
                "total": total_sections,
                "remaining": remaining,
            },
        },
        "ui_component": "tax_section_confirmed",
        "_ui_event": {
            "type": "tax_section_confirmed",
            "section": section,
        },
    }


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _unconfirm_for_input_type(filing, input_type: str) -> None:
    """Remove section confirmation when underlying data is updated.

    Maps tax_update_filing input_type to the corresponding confirmable section(s).
    """
    INPUT_TYPE_TO_SECTION = {
        "salary": ["salary"],
        "interest": ["interest"],
        "dividend": ["dividends"],
        "rent": ["house"],
        "capital_gains": ["capgains"],
        "deductions": ["deductions"],
        "other_income": ["other"],
        "crypto": ["crypto"],
        "freelance": ["freelance"],
        "winnings": ["winnings"],
        "house_property": ["house"],
        "tds": ["taxes_paid"],
    }

    affected_sections = INPUT_TYPE_TO_SECTION.get(input_type, [])
    for section in affected_sections:
        filing.unconfirm_section(section)


def _register_connectors(registry) -> None:
    """Register all available tax document connectors (graceful if missing)."""
    try:
        from finagent.connectors.form16 import Form16Connector
        registry.register(Form16Connector())
    except (ImportError, NotImplementedError):
        pass

    try:
        from finagent.connectors.bank_interest import BankInterestConnector
        registry.register(BankInterestConnector())
    except (ImportError, NotImplementedError):
        pass

    try:
        from finagent.connectors.mf_capital_gains import MFCapitalGainsConnector
        registry.register(MFCapitalGainsConnector())
    except (ImportError, NotImplementedError):
        pass

    try:
        from finagent.connectors.stock_pnl import StockPnLConnector
        registry.register(StockPnLConnector())
    except (ImportError, NotImplementedError):
        pass

    try:
        from finagent.connectors.ais import AISConnector
        registry.register(AISConnector())
    except (ImportError, NotImplementedError):
        pass


def _build_extraction_summary(
    domain: str, parsed_objects: list, filename: str
) -> dict:
    """Build a human-readable extraction summary from parsed connector output."""
    summary_parts = [f"Parsed {filename} (type: {domain})."]
    data: dict = {}
    confidence = 0.8

    if domain == "tax" and parsed_objects:
        obj = parsed_objects[0]
        if hasattr(obj, "gross_salary"):
            data["gross_salary"] = obj.gross_salary
            data["tds_deducted"] = obj.tds_deducted
            data["employer_name"] = obj.employer_name
            summary_parts.append(
                f"Employer: {obj.employer_name}, "
                f"Gross salary: ₹{obj.gross_salary:,.0f}, "
                f"TDS: ₹{obj.tds_deducted:,.0f}."
            )
            if hasattr(obj, "confidence"):
                confidence = obj.confidence
        elif isinstance(obj, dict):
            data = obj
            summary_parts.append(f"Extracted {len(obj)} fields.")

    elif domain == "bank_interest" and parsed_objects:
        obj = parsed_objects[0]
        if hasattr(obj, "savings_interest"):
            data["savings_interest"] = obj.savings_interest
            data["fd_interest"] = obj.fd_interest
            summary_parts.append(
                f"Savings interest: ₹{obj.savings_interest:,.0f}, "
                f"FD interest: ₹{obj.fd_interest:,.0f}."
            )
        elif isinstance(obj, dict):
            data = obj
            summary_parts.append(f"Extracted {len(obj)} fields.")

    elif domain == "capital_gains" and parsed_objects:
        obj = parsed_objects[0]
        if hasattr(obj, "equity_stcg"):
            data["equity_stcg"] = obj.equity_stcg
            data["equity_ltcg"] = obj.equity_ltcg
            summary_parts.append(
                f"Equity STCG: ₹{obj.equity_stcg:,.0f}, "
                f"Equity LTCG: ₹{obj.equity_ltcg:,.0f}."
            )
        elif isinstance(obj, dict):
            data = obj
            summary_parts.append(f"Extracted {len(obj)} fields.")
    else:
        if parsed_objects and isinstance(parsed_objects[0], dict):
            data = parsed_objects[0]
        summary_parts.append(f"Extracted {len(parsed_objects)} record(s).")

    return {
        "summary_text": " ".join(summary_parts),
        "data": data,
        "confidence": confidence,
        "domain": domain,
    }


def _apply_manual_input(filing, input_type: str, values: dict) -> None:
    """Apply manually entered values to the TaxFiling object."""
    if input_type == "interest":
        if "savings_interest" in values:
            filing.interest_income.savings_interest = float(values["savings_interest"])
        if "fd_interest" in values:
            filing.interest_income.fd_interest = float(values["fd_interest"])
        if "rd_interest" in values:
            filing.interest_income.rd_interest = float(values["rd_interest"])
        if "p2p_interest" in values:
            filing.interest_income.p2p_interest = float(values["p2p_interest"])
        if "bond_interest" in values:
            filing.interest_income.bond_interest = float(values["bond_interest"])
        if "epf_interest" in values:
            filing.interest_income.epf_interest = float(values["epf_interest"])
        if "refund_interest" in values:
            filing.interest_income.refund_interest = float(values["refund_interest"])
        if "other_interest" in values:
            filing.interest_income.other_interest = float(values["other_interest"])
        if "po_savings_interest" in values:
            filing.interest_income.po_savings_interest = float(values["po_savings_interest"])

    elif input_type == "rent":
        from finagent.models.tax import HousePropertyEntry
        if "monthly_rent" in values:
            annual = float(values["monthly_rent"]) * 12
        elif "annual_rent" in values:
            annual = float(values["annual_rent"])
        else:
            annual = 0
        if annual > 0:
            # Find or create let-out property
            let_out = [p for p in filing.house_property.properties if p.property_type == "let_out"]
            if let_out:
                let_out[0].annual_rent = annual
            else:
                entry = HousePropertyEntry(property_type="let_out", annual_rent=annual)
                filing.house_property.properties.append(entry)

    elif input_type == "capital_gains":
        if "equity_stcg" in values:
            filing.capital_gains.equity_stcg = float(values["equity_stcg"])
        if "equity_ltcg" in values:
            filing.capital_gains.equity_ltcg = float(values["equity_ltcg"])
        if "mf_stcg" in values:
            filing.capital_gains.mf_stcg = float(values["mf_stcg"])
        if "mf_ltcg" in values:
            filing.capital_gains.mf_ltcg = float(values["mf_ltcg"])
        if "debt_stcg" in values:
            filing.capital_gains.debt_stcg = float(values["debt_stcg"])
        if "debt_ltcg" in values:
            filing.capital_gains.debt_ltcg = float(values["debt_ltcg"])
        if "property_stcg" in values:
            filing.capital_gains.property_stcg = float(values["property_stcg"])
        if "property_ltcg" in values:
            filing.capital_gains.property_ltcg = float(values["property_ltcg"])
        if "property_sale" in values:
            filing.capital_gains.property_sale = float(values["property_sale"])
        if "property_cost" in values:
            filing.capital_gains.property_cost = float(values["property_cost"])
        if "property_improvement" in values:
            filing.capital_gains.property_improvement = float(values["property_improvement"])
        if "property_year" in values:
            filing.capital_gains.property_year = str(values["property_year"])
        if "gold_sale" in values:
            filing.capital_gains.gold_sale = float(values["gold_sale"])
        if "gold_cost" in values:
            filing.capital_gains.gold_cost = float(values["gold_cost"])
        if "gold_year" in values:
            filing.capital_gains.gold_year = str(values["gold_year"])
        if "rsu_sale" in values:
            filing.capital_gains.rsu_sale = float(values["rsu_sale"])
        if "rsu_cost" in values:
            filing.capital_gains.rsu_cost = float(values["rsu_cost"])
        if "rsu_is_ltcg" in values:
            filing.capital_gains.rsu_is_ltcg = bool(values["rsu_is_ltcg"])
        if "fno_profit" in values:
            filing.capital_gains.fno_profit = float(values["fno_profit"])
        if "fno_turnover" in values:
            filing.capital_gains.fno_turnover = float(values["fno_turnover"])
        if "grandfathered_amount" in values:
            filing.capital_gains.grandfathered_amount = float(values["grandfathered_amount"])

    elif input_type == "deductions":
        # Section 80C
        if "ppf" in values:
            filing.deductions.ppf_contribution = float(values["ppf"])
        if "elss" in values:
            filing.deductions.elss_investment = float(values["elss"])
        if "epf" in values:
            filing.deductions.epf_contribution = float(values["epf"])
        if "life_insurance" in values:
            filing.deductions.life_insurance = float(values["life_insurance"])
        if "nsc" in values:
            filing.deductions.nsc = float(values["nsc"])
        if "tuition_fees" in values:
            filing.deductions.tuition_fees = float(values["tuition_fees"])
        if "home_loan_principal" in values:
            filing.deductions.home_loan_principal = float(values["home_loan_principal"])
        if "sukanya_samriddhi" in values:
            filing.deductions.sukanya_samriddhi = float(values["sukanya_samriddhi"])
        if "tax_saver_fd" in values:
            filing.deductions.tax_saver_fd = float(values["tax_saver_fd"])
        # Section 80CCD(1B) — NPS
        if "nps" in values:
            filing.deductions.nps_additional = float(values["nps"])
        # Section 80CCD(2) — Employer NPS
        if "employer_nps" in values:
            filing.deductions.employer_nps_80ccd2 = float(values["employer_nps"])
        # Section 80D — Medical insurance
        if "health_insurance_self" in values:
            filing.deductions.self_premium = float(values["health_insurance_self"])
        if "health_insurance_parents" in values:
            filing.deductions.parents_premium = float(values["health_insurance_parents"])
        if "preventive_health" in values:
            filing.deductions.preventive_health = float(values["preventive_health"])
        # Section 80E — Education loan
        if "education_loan_interest" in values:
            filing.deductions.education_loan_interest = float(values["education_loan_interest"])
        # Section 80EEB — EV loan
        if "ev_loan_interest" in values:
            filing.deductions.ev_loan_interest = float(values["ev_loan_interest"])
        # Section 80G — Donations
        if "donations_100_pct" in values:
            filing.deductions.donations_100_pct = float(values["donations_100_pct"])
        if "donations_50_pct" in values:
            filing.deductions.donations_50_pct = float(values["donations_50_pct"])
        # Section 80GG — Rent without HRA
        if "rent_80gg_monthly" in values:
            filing.deductions.rent_80gg_monthly = float(values["rent_80gg_monthly"])
        if "rent_80gg_months" in values:
            filing.deductions.rent_80gg_months = int(values["rent_80gg_months"])
        # Section 80DD/80U/80DDB — Disability & disease
        if "disability_dependent" in values:
            filing.deductions.disability_dependent = float(values["disability_dependent"])
        if "disability_self" in values:
            filing.deductions.disability_self = float(values["disability_self"])
        if "specified_disease" in values:
            filing.deductions.specified_disease = float(values["specified_disease"])
        # Section 80TTA/80TTB
        if "savings_interest_deduction" in values:
            filing.deductions.savings_interest_deduction = float(values["savings_interest_deduction"])
        # Section 24(b) — Home loan interest
        if "home_loan_interest" in values:
            filing.deductions.home_loan_interest = float(values["home_loan_interest"])

    elif input_type == "other_income":
        if "other" in values:
            filing.other_income.other_sources = float(values["other"])
        if "other_sources" in values:
            filing.other_income.other_sources = float(values["other_sources"])

    elif input_type == "dividend":
        if "total" in values:
            filing.dividend_income.total = float(values["total"])
        if "dividend" in values:
            filing.dividend_income.total = float(values["dividend"])

    elif input_type == "salary":
        if "gross_salary" in values:
            filing.salary.gross_salary = float(values["gross_salary"])
        if "perquisites" in values:
            filing.salary.perquisites = float(values["perquisites"])
        if "profits_in_lieu" in values:
            filing.salary.profits_in_lieu = float(values["profits_in_lieu"])
        if "hra_exemption" in values:
            filing.salary.hra_exemption = float(values["hra_exemption"])
        if "lta_exemption" in values:
            filing.salary.lta_exemption = float(values["lta_exemption"])
        if "other_exemptions" in values:
            filing.salary.other_exemptions = float(values["other_exemptions"])
        if "standard_deduction" in values:
            filing.salary.standard_deduction = float(values["standard_deduction"])
        if "professional_tax" in values:
            filing.salary.professional_tax = float(values["professional_tax"])
        if "entertainment_allowance" in values:
            filing.salary.entertainment_allowance = float(values["entertainment_allowance"])
        if "tds_deducted" in values:
            filing.salary.tds_deducted = float(values["tds_deducted"])
        if "employer_name" in values:
            filing.salary.employer_name = str(values["employer_name"])

    elif input_type == "crypto":
        if "sale_value" in values:
            filing.crypto_income.sale_value = float(values["sale_value"])
        if "cost" in values or "cost_of_acquisition" in values:
            filing.crypto_income.cost_of_acquisition = float(
                values.get("cost", values.get("cost_of_acquisition", 0))
            )

    elif input_type == "freelance":
        if "gross_receipts" in values:
            filing.freelance_income.gross_receipts = float(values["gross_receipts"])
        if "expenses" in values:
            filing.freelance_income.expenses = float(values["expenses"])
        if "use_presumptive" in values:
            filing.freelance_income.use_presumptive = bool(values["use_presumptive"])

    elif input_type == "winnings":
        if "total" in values:
            filing.winnings_income.total = float(values["total"])

    elif input_type == "house_property":
        from finagent.models.tax import HousePropertyEntry
        prop_type = str(values.get("property_type", "let_out"))
        # Find existing property of this type or create new
        existing = [p for p in filing.house_property.properties if p.property_type == prop_type]
        if existing:
            entry = existing[0]
        else:
            entry = HousePropertyEntry(property_type=prop_type)
            filing.house_property.properties.append(entry)
        if "annual_rent" in values:
            entry.annual_rent = float(values["annual_rent"])
        if "monthly_rent" in values:
            entry.annual_rent = float(values["monthly_rent"]) * 12
        if "municipal_tax" in values:
            entry.municipal_tax = float(values["municipal_tax"])
        if "loan_interest" in values:
            entry.loan_interest = float(values["loan_interest"])
        if "pre_construction_interest" in values:
            entry.pre_construction_interest = float(values["pre_construction_interest"])

    elif input_type == "tds":
        if "tds_salary" in values:
            filing.tds_salary = float(values["tds_salary"])
        if "tds_non_salary" in values:
            filing.tds_non_salary = float(values["tds_non_salary"])
        if "tcs" in values:
            filing.tcs = float(values["tcs"])
        if "advance_tax" in values:
            filing.advance_tax_paid = float(values["advance_tax"])
        if "self_assessment_tax" in values:
            filing.self_assessment_tax_paid = float(values["self_assessment_tax"])


def _build_regime_comparison(filing) -> dict:
    """Build a side-by-side regime comparison dict for the UI."""
    comparison: dict = {"old_regime": None, "new_regime": None}

    if filing.old_regime:
        comparison["old_regime"] = {
            "gross_total_income": filing.old_regime.gross_total_income,
            "total_deductions": filing.old_regime.total_deductions,
            "deduction_breakdown": filing.old_regime.deduction_breakdown,
            "taxable_income": filing.old_regime.taxable_income,
            "tax_on_income": filing.old_regime.tax_on_income,
            "surcharge": filing.old_regime.surcharge,
            "cess": filing.old_regime.cess,
            "rebate_87a": filing.old_regime.rebate_87a,
            "total_tax_liability": filing.old_regime.total_tax_liability,
            "tds_already_paid": filing.old_regime.tds_already_paid,
            "advance_tax_paid": filing.old_regime.advance_tax_paid,
            "self_assessment_tax_paid": filing.old_regime.self_assessment_tax,
            "tax_refund_or_payable": filing.old_regime.tax_refund_or_payable,
            "effective_tax_rate": filing.old_regime.effective_tax_rate,
        }

    if filing.new_regime:
        comparison["new_regime"] = {
            "gross_total_income": filing.new_regime.gross_total_income,
            "total_deductions": filing.new_regime.total_deductions,
            "deduction_breakdown": filing.new_regime.deduction_breakdown,
            "taxable_income": filing.new_regime.taxable_income,
            "tax_on_income": filing.new_regime.tax_on_income,
            "surcharge": filing.new_regime.surcharge,
            "cess": filing.new_regime.cess,
            "rebate_87a": filing.new_regime.rebate_87a,
            "total_tax_liability": filing.new_regime.total_tax_liability,
            "tds_already_paid": filing.new_regime.tds_already_paid,
            "advance_tax_paid": filing.new_regime.advance_tax_paid,
            "self_assessment_tax_paid": filing.new_regime.self_assessment_tax,
            "tax_refund_or_payable": filing.new_regime.tax_refund_or_payable,
            "effective_tax_rate": filing.new_regime.effective_tax_rate,
        }

    return comparison


def _format_issues(issues: list) -> list[dict]:
    """Format reconciliation issues for the UI."""
    formatted = []
    for issue in issues:
        if hasattr(issue, "severity"):
            formatted.append({
                "type": issue.type,
                "severity": issue.severity.value,
                "message": issue.message,
                "amount_difference": getattr(issue, "amount_difference", 0),
            })
        elif isinstance(issue, dict):
            formatted.append(issue)
    return formatted


def _estimate_marginal_rate(filing) -> float:
    """Estimate the marginal tax rate based on taxable income (old regime).

    Reads slab config from JSON — no hardcoded values.
    Includes 4% cess in effective rate.
    """
    config = _load_tax_config()
    taxable = 0.0
    if filing.old_regime:
        taxable = filing.old_regime.taxable_income
    elif filing.salary:
        taxable = filing.salary.gross_salary - config["standard_deduction"]

    # Walk slabs to find marginal rate
    rate = 0.0
    for slab in config["slabs"]:
        if taxable >= slab["min"]:
            rate = slab["rate"]

    # Include cess for effective marginal rate
    return rate * (1 + config["cess"]["rate"])
