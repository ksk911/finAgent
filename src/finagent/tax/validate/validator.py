"""Tax filing validator — two-layer validation before ITR export.

Layer 1: validate_filing() — checks TaxFiling data model (personal info,
         income sanity, ITR form eligibility) before JSON generation.

Layer 2: validate_itr_json() — validates generated ITR JSON against the
         official CBDT JSON Schema (draft-04) for the relevant form.

Both layers return (errors, warnings). Errors block export; warnings are
informational but don't prevent download.

Usage:
    from finagent.tax.validate import validate_filing, validate_itr_json

    errors, warnings = validate_filing(filing)
    if errors:
        # Block export, show errors to user
        ...

    itr_json = build_itr1_json(filing)  # or build_itr2_json
    schema_errors, schema_warnings = validate_itr_json(itr_json, filing.itr_form.value)
    if schema_errors:
        # Block export, show schema errors to user
        ...
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from finagent.models.tax import ITRForm, TaxFiling, TaxRegime

log = logging.getLogger("finagent.tax.validator")


# ---------------------------------------------------------------------------
# Layer 1: Filing-level validation (pre-JSON generation)
# ---------------------------------------------------------------------------

# Regex patterns
_PAN_PATTERN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
_IFSC_PATTERN = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
_PIN_PATTERN = re.compile(r"^\d{6}$")
_MOBILE_PATTERN = re.compile(r"^\d{10}$")
_EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def validate_filing(filing: TaxFiling) -> tuple[list[str], list[str]]:
    """Validate a TaxFiling before ITR JSON generation.

    Checks personal info completeness, income sanity, and ITR form eligibility.

    Args:
        filing: A TaxFiling that has been computed (old/new regime populated).

    Returns:
        Tuple of (errors, warnings).
        - errors: Issues that MUST be fixed before export (blocks download).
        - warnings: Informational issues (export still allowed).
    """
    errors: list[str] = []
    warnings: list[str] = []

    # --- Personal Info checks ---
    _validate_personal_info(filing, errors, warnings)

    # --- Income sanity checks ---
    _validate_income(filing, errors, warnings)

    # --- ITR form eligibility ---
    _validate_itr_form_eligibility(filing, errors, warnings)

    # --- Computation presence ---
    _validate_computation(filing, errors, warnings)

    # --- Deduction sanity ---
    _validate_deductions(filing, errors, warnings)

    log.info(
        "validate_filing: %d errors, %d warnings",
        len(errors), len(warnings),
    )
    return errors, warnings


def _validate_personal_info(
    filing: TaxFiling, errors: list[str], warnings: list[str]
) -> None:
    """Check personal info fields are complete and valid."""
    pi = filing.personal_info

    # Name
    if pi.first_name or pi.last_name:
        if not pi.first_name or len(pi.first_name.strip()) < 1:
            errors.append("First name is required.")
        if not pi.last_name or len(pi.last_name.strip()) < 1:
            errors.append("Last name / surname is required.")
    elif not pi.name or len(pi.name.strip()) < 2:
        errors.append("Name is required (at least 2 characters).")

    # PAN
    if not pi.pan:
        errors.append("PAN is required for ITR filing.")
    elif not _PAN_PATTERN.match(pi.pan.upper()):
        errors.append(
            f"PAN format invalid: '{pi.pan}'. Expected format: ABCDE1234F."
        )

    # Aadhaar
    aadhaar_digits = re.sub(r"[^0-9]", "", pi.aadhaar or "")
    if not aadhaar_digits:
        errors.append("Aadhaar number is required for ITR filing.")
    elif len(aadhaar_digits) != 12:
        errors.append(
            f"Aadhaar must be exactly 12 digits (got {len(aadhaar_digits)})."
        )

    # Date of birth
    if not pi.dob:
        errors.append("Date of birth is required.")

    # Address
    if not pi.address or len(pi.address.strip()) < 5:
        errors.append("Address is required (at least 5 characters).")
    if not pi.city:
        errors.append("City is required.")
    if not pi.state:
        errors.append("State is required.")
    if not pi.pin_code:
        errors.append("PIN code is required.")
    elif not _PIN_PATTERN.match(pi.pin_code):
        errors.append(f"PIN code must be 6 digits (got '{pi.pin_code}').")

    # Contact
    if pi.mobile and not _MOBILE_PATTERN.match(pi.mobile):
        warnings.append(
            f"Mobile number should be 10 digits (got '{pi.mobile}')."
        )
    if pi.email and not _EMAIL_PATTERN.match(pi.email):
        warnings.append(f"Email format looks invalid: '{pi.email}'.")

    # Bank details (required for refund)
    if not pi.bank_name:
        errors.append("Bank name is required for refund processing.")
    if not pi.bank_account:
        errors.append("Bank account number is required.")
    elif not (9 <= len(re.sub(r"[^0-9]", "", pi.bank_account)) <= 18):
        errors.append("Bank account must be 9-18 digits.")
    if not pi.bank_ifsc:
        errors.append("Bank IFSC code is required.")
    elif not _IFSC_PATTERN.match(pi.bank_ifsc.upper()):
        errors.append(
            f"IFSC format invalid: '{pi.bank_ifsc}'. Expected: ABCD0123456."
        )


def _validate_income(
    filing: TaxFiling, errors: list[str], warnings: list[str]
) -> None:
    """Check income values for sanity."""
    salary = filing.salary
    interest = filing.interest_income
    cg = filing.capital_gains

    # At least one income source must have data
    has_income = (
        salary.gross_salary > 0
        or interest.total > 0
        or filing.dividend_income.total > 0
        or filing.other_income.other_sources > 0
        or cg.equity_stcg > 0
        or cg.equity_ltcg > 0
        or filing.freelance_income.gross_receipts > 0
        or filing.crypto_income.sale_value > 0
        or filing.winnings_income.total > 0
        or filing.house_property.net_income != 0
    )
    if not has_income:
        errors.append(
            "No income data found. Upload Form 16 or enter income manually."
        )

    # TDS should not exceed gross salary (sanity check)
    if salary.tds_deducted > 0 and salary.gross_salary > 0:
        if salary.tds_deducted > salary.gross_salary:
            warnings.append(
                f"TDS (₹{salary.tds_deducted:,.0f}) exceeds gross salary "
                f"(₹{salary.gross_salary:,.0f}). Please verify."
            )

    # No negative income values (except house property loss)
    if salary.gross_salary < 0:
        errors.append("Gross salary cannot be negative.")
    if interest.total < 0:
        errors.append("Interest income cannot be negative.")
    if filing.dividend_income.total < 0:
        errors.append("Dividend income cannot be negative.")
    if cg.equity_stcg < 0:
        warnings.append(
            "Equity STCG is negative (loss). Ensure this is intentional."
        )

    # Crypto: cost should not exceed sale value significantly (flagged, not blocked)
    if filing.crypto_income.sale_value > 0:
        if filing.crypto_income.cost_of_acquisition > filing.crypto_income.sale_value * 2:
            warnings.append(
                "Crypto cost of acquisition is much higher than sale value. "
                "Note: crypto losses cannot be set off against other income."
            )


def _validate_itr_form_eligibility(
    filing: TaxFiling, errors: list[str], warnings: list[str]
) -> None:
    """Check that the selected ITR form matches the income profile."""
    if filing.itr_form is None:
        warnings.append(
            "ITR form has not been determined. It will be auto-detected."
        )
        return

    if filing.itr_form == ITRForm.ITR1:
        # ITR-1 constraints
        total_income = (
            filing.salary.gross_salary
            + filing.interest_income.total
            + filing.dividend_income.total
            + filing.other_income.other_sources
        )
        if total_income > 5000000:
            errors.append(
                f"Total income ₹{total_income:,.0f} exceeds ₹50L limit for ITR-1. "
                f"ITR-2 is required."
            )

        if filing.freelance_income.gross_receipts > 0:
            errors.append(
                "Freelance/business income requires ITR-2 (not allowed in ITR-1)."
            )

        if filing.crypto_income.sale_value > 0:
            errors.append(
                "Crypto/VDA income requires ITR-2 (not allowed in ITR-1)."
            )

        if filing.capital_gains.equity_stcg > 0:
            errors.append(
                "Equity STCG requires ITR-2 (not allowed in ITR-1)."
            )

        if filing.capital_gains.equity_ltcg > 125000:
            errors.append(
                f"Equity LTCG ₹{filing.capital_gains.equity_ltcg:,.0f} exceeds "
                f"₹1.25L allowed in ITR-1. ITR-2 is required."
            )

        if filing.capital_gains.fno_profit != 0 or filing.capital_gains.fno_turnover > 0:
            errors.append(
                "F&O income/loss requires ITR-2 (not allowed in ITR-1)."
            )

        if len(filing.house_property.properties) > 1:
            errors.append(
                "Multiple house properties require ITR-2 (ITR-1 allows only 1)."
            )


def _validate_computation(
    filing: TaxFiling, errors: list[str], warnings: list[str]
) -> None:
    """Ensure tax computation has been run."""
    if filing.old_regime is None and filing.new_regime is None:
        errors.append(
            "Tax computation has not been run. Use /tax/compute first."
        )

    if filing.recommended_regime is None:
        warnings.append("No regime recommendation set. Defaulting to new regime.")


def _validate_deductions(
    filing: TaxFiling, errors: list[str], warnings: list[str]
) -> None:
    """Check deduction sanity."""
    d = filing.deductions
    regime = filing.recommended_regime or TaxRegime.NEW

    # If new regime is recommended, warn about deductions that won't apply
    if regime == TaxRegime.NEW:
        total_old_only_deductions = (
            d.sec_80c_total + d.nps_additional + d.self_premium
            + d.parents_premium + d.education_loan_interest
            + d.donations_100_pct + d.donations_50_pct
        )
        if total_old_only_deductions > 0:
            warnings.append(
                f"Deductions of ₹{total_old_only_deductions:,.0f} are claimed but "
                f"new regime is recommended. These won't reduce your tax under new regime "
                f"(only 80CCD(2) employer NPS applies)."
            )

    # 80C cap check — use raw sum, not the capped property
    raw_80c = (
        d.epf_contribution + d.ppf_contribution + d.elss_investment
        + d.life_insurance + d.nsc + d.tuition_fees
        + d.home_loan_principal + d.sukanya_samriddhi + d.tax_saver_fd
    )
    if raw_80c > 150000:
        warnings.append(
            f"80C investments total ₹{raw_80c:,.0f} but cap is ₹1,50,000. "
            f"Excess of ₹{raw_80c - 150000:,.0f} will not be allowed."
        )

    # Home loan interest cap for self-occupied
    for prop in filing.house_property.properties:
        if prop.property_type == "self_occupied" and prop.loan_interest > 200000:
            warnings.append(
                f"Home loan interest ₹{prop.loan_interest:,.0f} for self-occupied "
                f"property exceeds ₹2L cap under Sec 24(b). Will be capped."
            )

    # Advance tax paid vs total liability
    if filing.recommended_regime:
        computation = (
            filing.new_regime if filing.recommended_regime == TaxRegime.NEW
            else filing.old_regime
        )
        if computation and filing.advance_tax_paid > 0:
            if filing.advance_tax_paid > computation.total_tax_liability * 1.5:
                warnings.append(
                    f"Advance tax paid (₹{filing.advance_tax_paid:,.0f}) seems high "
                    f"relative to tax liability (₹{computation.total_tax_liability:,.0f}). "
                    f"You may be due a refund."
                )


# ---------------------------------------------------------------------------
# Layer 2: ITR JSON schema validation (post-generation)
# ---------------------------------------------------------------------------


def validate_itr_json(
    itr_json: dict, itr_form: str
) -> tuple[list[str], list[str]]:
    """Validate generated ITR JSON against the official CBDT schema.

    Uses jsonschema (draft-04) to check structural correctness of the
    generated JSON before it's sent to the user for portal upload.

    Args:
        itr_json: The generated ITR JSON dictionary.
        itr_form: "ITR-1" or "ITR-2".

    Returns:
        Tuple of (errors, warnings).
        - errors: Schema violations that will cause portal rejection.
        - warnings: Extra fields or minor issues (portal may accept).
    """
    try:
        from jsonschema import Draft4Validator
    except ImportError:
        log.warning("jsonschema library not available — skipping schema validation")
        return [], ["Schema validation skipped (jsonschema not installed)."]

    data_dir = Path(__file__).resolve().parent.parent / "data"

    if itr_form == "ITR-1":
        schema_path = data_dir / "itr1_schema_ay2026_27.json"
    elif itr_form == "ITR-2":
        schema_path = data_dir / "itr2_schema_ay2026_27.json"
    else:
        return [f"Unknown ITR form: {itr_form}"], []

    if not schema_path.exists():
        log.warning("Schema file not found: %s", schema_path)
        return [], [f"Schema file not found for {itr_form} — validation skipped."]

    with open(schema_path) as f:
        schema = json.load(f)

    validator = Draft4Validator(schema)
    errors: list[str] = []
    warnings: list[str] = []

    for error in sorted(
        validator.iter_errors(itr_json), key=lambda e: list(e.path)
    ):
        # Build a human-readable path
        path_parts = [str(p) for p in error.absolute_path]
        path_str = " → ".join(path_parts) if path_parts else "(root)"

        msg = f"{path_str}: {error.message}"

        # Classify severity:
        # - additionalProperties = warning (extra fields, portal may ignore)
        # - everything else = error (will cause portal rejection)
        if error.validator == "additionalProperties":
            # Truncate long messages
            if len(msg) > 200:
                msg = msg[:200] + "..."
            warnings.append(f"Extra field: {msg}")
        else:
            # Truncate very long schema error messages
            if len(msg) > 300:
                msg = msg[:300] + "..."
            errors.append(msg)

    log.info(
        "validate_itr_json(%s): %d errors, %d warnings",
        itr_form, len(errors), len(warnings),
    )
    return errors, warnings


# ---------------------------------------------------------------------------
# Layer 3: CBDT e-Filing business rules validation (post-generation)
# ---------------------------------------------------------------------------
#
# Implemented in separate modules per ITR form:
#   - cbdt_rules_itr1.py — 339 Category A rules for ITR-1
#   - cbdt_rules_itr2.py — ITR-2 rules (to be populated)
#
# Reference PDFs stored in src/finagent/tax/data/


def validate_cbdt_rules(
    itr_json: dict, itr_form: str
) -> tuple[list[str], list[str]]:
    """Validate generated ITR JSON against CBDT e-Filing business rules.

    These are arithmetic consistency checks, deduction cap validations,
    and regime-specific restrictions that the portal enforces at upload time.
    Failing Category A rules means the portal will reject the upload.

    Dispatches to form-specific modules:
    - ITR-1: finagent.tax.validate.cbdt_rules_itr1
    - ITR-2: finagent.tax.validate.cbdt_rules_itr2

    Args:
        itr_json: The generated ITR JSON dictionary.
        itr_form: "ITR-1" or "ITR-2".

    Returns:
        Tuple of (errors, warnings).
        - errors: Category A violations (portal will reject).
        - warnings: Category B/D violations (portal accepts with notice).
    """
    if itr_form == "ITR-1":
        from finagent.tax.validate.cbdt_rules_itr1 import validate
        return validate(itr_json)
    elif itr_form == "ITR-2":
        from finagent.tax.validate.cbdt_rules_itr2 import validate
        return validate(itr_json)
    else:
        return [f"No CBDT rules defined for form: {itr_form}"], []

