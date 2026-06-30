"""Form 16 PDF connector using custom text-based parser (pdfplumber + regex)."""
import logging
from dataclasses import dataclass, field
from pathlib import Path

from .base import Connector
from finagent.models.tax import SalaryIncome, Deductions

log = logging.getLogger("finagent.connector.form16")


@dataclass
class Form16PersonalInfo:
    """Personal and employer info extracted from Form 16 Part A.

    These fields are needed for ITR filing but not for tax computation.
    """

    # Employee details
    employee_name: str = ""
    employee_pan: str = ""
    employee_address: str = ""
    employee_dob: str = ""  # DD/MM/YYYY or DD-Mon-YYYY if present

    # Employer details
    employer_name: str = ""
    employer_address: str = ""
    employer_tan: str = ""

    # Employment period
    assessment_year: str = ""
    period_from: str = ""  # Employment start date
    period_to: str = ""  # Employment end date


@dataclass
class Form16Result:
    """Parsed result from a single Form 16 PDF."""

    salary: SalaryIncome
    deductions: Deductions
    confidence: float  # 0.0 to 1.0
    personal_info: Form16PersonalInfo = field(default_factory=Form16PersonalInfo)


# --- Pure helpers (no I/O) — directly unit-testable with text strings --------


def _extract_pdf_text(file_path: Path) -> str | None:
    """First-3-pages text (lowercased), or None if the PDF can't be read.

    The single function touching pdfplumber. ``None`` (unreadable) and ``""``
    (readable but empty) both tell ``detect()`` to accept and let ``parse()``
    handle the password/errors.
    """
    try:
        import pdfplumber

        with pdfplumber.open(file_path) as pdf:
            return "".join((page.extract_text() or "") for page in pdf.pages[:3]).lower()
    except Exception:
        return None


def _has_form16_markers(text: str, markers) -> bool:
    """Pure: at least 2 Form 16 markers present in the text."""
    t = text.lower()
    return sum(1 for m in markers if m in t) >= 2


class Form16Connector(Connector):
    """Parses Form 16 PDFs into SalaryIncome + Deductions using text-based extraction.

    Uses pdfplumber for text extraction and regex patterns for field parsing.
    No external Form16x dependency required.
    """

    # Text markers that identify a Form 16 PDF
    _FORM16_MARKERS = [
        "form no. 16",
        "form 16",
        "certificate under section 203",
        "tax deducted at source",
        "part a",
        "part b",
    ]

    def detect(self, file_path: Path) -> bool:
        """Check if the file is a PDF containing Form 16 markers."""
        if file_path.suffix.lower() != ".pdf":
            return False
        text = _extract_pdf_text(file_path)
        # Unreadable (None) or empty (image/encrypted) → accept; let parse()
        # handle the password / errors. Otherwise decide by marker count.
        if not text:
            return True
        return _has_form16_markers(text, self._FORM16_MARKERS)

    def target_domain(self) -> str:
        return "tax"

    def parse(self, file_path: Path, password: str = "") -> list[Form16Result]:
        """Parse Form 16 PDF into SalaryIncome + Deductions.

        Uses pdfplumber text extraction + regex-based field parsing.
        Returns a list containing a single Form16Result with salary income,
        deductions, and extraction confidence score.
        """
        from .form16_text_parser import parse_form16_pdf

        log.info(f"Parsing Form 16: {file_path.name}")

        result = parse_form16_pdf(file_path, password=password)

        log.info(f"Text parser result keys: {list(result.keys())}")

        # Detailed logging of what was extracted
        form16 = result.get("form16", {})
        part_a = form16.get("part_a", {})
        part_b = form16.get("part_b", {})
        employer = part_a.get("employer", {})
        employee = part_a.get("employee", {})
        gross_salary_section = part_b.get("gross_salary", {})
        quarterly_tds = part_a.get("quarterly_tds_summary", {})
        total_tds = quarterly_tds.get("total_tds", {})

        log.info(f"  employer.name = {employer.get('name')}")
        log.info(f"  employer.tan = {employer.get('tan')}")
        log.info(f"  employee.name = {employee.get('name')}")
        log.info(f"  employee.pan = {employee.get('pan')}")
        log.info(f"  gross_salary.total = {gross_salary_section.get('total')}")
        log.info(f"  gross_salary.section_17_1 = {gross_salary_section.get('section_17_1_salary')}")
        log.info(f"  gross_salary.perquisites = {gross_salary_section.get('section_17_2_perquisites')}")
        log.info(f"  total_tds.deducted = {total_tds.get('deducted')}")
        log.info(f"  total_tds.deposited = {total_tds.get('deposited')}")

        # Map to domain models
        salary = self._map_salary(result)
        deductions = self._map_deductions(result)
        personal_info = self._map_personal_info(result)
        confidence = self._compute_confidence(result)

        log.info(
            f"Extracted: employer={salary.employer_name}, "
            f"gross_salary=₹{salary.gross_salary:,.0f}, "
            f"tds=₹{salary.tds_deducted:,.0f}, confidence={confidence:.2f}"
        )

        return [Form16Result(
            salary=salary,
            deductions=deductions,
            confidence=confidence,
            personal_info=personal_info,
        )]

    def _decrypt_pdf(self, file_path: Path, password: str) -> Path:
        """Decrypt a password-protected PDF and return path to decrypted temp file."""
        import tempfile
        from pypdf import PdfReader, PdfWriter

        reader = PdfReader(str(file_path))
        log.info(f"PDF encrypted: {reader.is_encrypted}")

        if reader.is_encrypted:
            # Try multiple password variants (case-insensitive attempt)
            candidates = [password, password.lower(), password.upper()]
            seen = set()
            candidates = [c for c in candidates if not (c in seen or seen.add(c))]

            decrypted = False
            for candidate in candidates:
                result = reader.decrypt(candidate)
                log.info(f"Decrypt attempt: result={result} (0=failed, 1=user, 2=owner)")
                if result != 0:
                    decrypted = True
                    break

            if not decrypted:
                raise ValueError(
                    "Incorrect PDF password. Please check and try again."
                )

        log.info(f"Pages after decrypt: {len(reader.pages)}")

        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)

        tmp = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
        with open(tmp.name, "wb") as f:
            writer.write(f)

        log.debug(f"Decrypted PDF saved to: {tmp.name} ({Path(tmp.name).stat().st_size} bytes)")
        return Path(tmp.name)

    def parse_multiple(self, file_paths: list[Path], passwords: dict[str, str] | None = None) -> Form16Result:
        """Parse multiple Form 16 PDFs (multi-employer) and consolidate.

        Args:
            file_paths: List of Form 16 PDF paths.
            passwords: Optional dict mapping filename to password.

        Returns:
            Consolidated Form16Result with combined salary and TDS.
        """
        passwords = passwords or {}
        all_results: list[Form16Result] = []

        for path in file_paths:
            pw = passwords.get(path.name, "")
            results = self.parse(path, password=pw)
            all_results.extend(results)

        if not all_results:
            raise ValueError("No Form 16 data could be extracted from provided files.")

        if len(all_results) == 1:
            return all_results[0]

        # Consolidate multiple employers
        return self._consolidate(all_results)

    def _map_salary(self, result) -> SalaryIncome:
        """Map text parser dict result to SalaryIncome dataclass."""
        form16 = _safe_get(result, "form16", {})
        part_a = _safe_get(form16, "part_a", {})
        part_b = _safe_get(form16, "part_b", {})

        # Employer and employee info
        employer = _safe_get(part_a, "employer", {})
        assessment_year = _safe_get(part_a, "assessment_year", "") or ""

        # Gross salary components
        # Note: The calculator adds gross_salary + perquisites + profits_in_lieu,
        # so we use section_17_1 (salary excl. perquisites) as gross_salary
        # to avoid double-counting since Form 16's "total" already includes them.
        gross_salary_section = _safe_get(part_b, "gross_salary", {})
        gross_salary = _safe_float(_safe_get(gross_salary_section, "section_17_1_salary", 0))
        perquisites = _safe_float(_safe_get(gross_salary_section, "section_17_2_perquisites", 0))
        profits_in_lieu = _safe_float(_safe_get(gross_salary_section, "section_17_3_profits_in_lieu", 0))

        # Fallback: if section_17_1 not available, use total minus perquisites
        if gross_salary == 0:
            total = _safe_float(_safe_get(gross_salary_section, "total", 0))
            gross_salary = total - perquisites - profits_in_lieu

        # Exemptions under Section 10
        allowances = _safe_get(part_b, "allowances_exempt_under_section_10", {})
        hra_exemption = _safe_float(_safe_get(allowances, "house_rent_allowance", 0))
        lta_exemption = _safe_float(_safe_get(allowances, "leave_travel_allowance", 0))
        total_exemption = _safe_float(_safe_get(allowances, "total_exemption", 0))
        other_exemptions = _safe_float(total_exemption - hra_exemption - lta_exemption) if total_exemption else 0.0

        # Section 16 deductions
        sec16 = _safe_get(part_b, "deductions_under_section_16", {})
        standard_deduction = _safe_float(_safe_get(sec16, "standard_deduction", 0))
        professional_tax = _safe_float(_safe_get(sec16, "professional_tax", 0))

        # Infer standard deduction if parser returned 0
        if standard_deduction == 0:
            income_chargeable = _safe_float(_safe_get(part_b, "income_chargeable_under_salaries", 0))
            gross_total_sal = _safe_float(_safe_get(gross_salary_section, "total", 0))
            total_exemption_val = _safe_float(_safe_get(allowances, "total_exemption", 0))
            if income_chargeable > 0 and gross_total_sal > 0:
                implied_sec16 = gross_total_sal - total_exemption_val - income_chargeable
                if implied_sec16 >= 50000:
                    if implied_sec16 <= 75000:
                        standard_deduction = implied_sec16
                    else:
                        standard_deduction = 75000
                        if professional_tax == 0:
                            professional_tax = implied_sec16 - 75000
            # Final fallback: use statutory ₹75K for AY 2026-27
            if standard_deduction == 0:
                standard_deduction = 75000

        # TDS from Part A quarterly summary
        quarterly_tds = _safe_get(part_a, "quarterly_tds_summary", {})
        total_tds = _safe_get(quarterly_tds, "total_tds", {})
        tds_deducted = _safe_float(_safe_get(total_tds, "deducted", 0))
        tds_deposited = _safe_float(_safe_get(total_tds, "deposited", 0))

        return SalaryIncome(
            employer_name=_safe_get(employer, "name", "") or "",
            employer_tan=_safe_get(employer, "tan", "") or "",
            employer_address=_safe_get(employer, "address", "") or "",
            employer_city=_safe_get(employer, "city", "") or "",
            employer_state=_safe_get(employer, "state", "") or "",
            employer_pin_code=_safe_get(employer, "pin_code", "") or _safe_get(employer, "pincode", "") or "",
            assessment_year=assessment_year,
            gross_salary=gross_salary,
            perquisites=perquisites,
            profits_in_lieu=profits_in_lieu,
            hra_exemption=hra_exemption,
            lta_exemption=lta_exemption,
            other_exemptions=other_exemptions,
            standard_deduction=standard_deduction,
            professional_tax=professional_tax,
            tds_deducted=tds_deducted,
            tds_deposited=tds_deposited,
            salary_breakup=_safe_get(form16, "salary_breakup", []) or [],
        )

    def _map_deductions(self, result) -> Deductions:
        """Map text parser dict Chapter VI-A to Deductions dataclass."""
        form16 = _safe_get(result, "form16", {})
        part_b = _safe_get(form16, "part_b", {})
        chapter_vi_a = _safe_get(part_b, "chapter_vi_a_deductions", {})

        # Section 80C
        sec_80c = _safe_get(chapter_vi_a, "section_80C", {})
        sec_80c_total = _safe_float(_safe_get(sec_80c, "gross_amount", _safe_get(sec_80c, "deductible_amount", 0)))

        # Text parser doesn't break down 80C into individual components,
        # so assign the total to epf as a placeholder
        epf = sec_80c_total if sec_80c_total > 0 else 0.0

        # Section 80CCD(1B) — NPS
        sec_80ccd_1b = _safe_get(chapter_vi_a, "section_80CCD_1B", {})
        nps_additional = _safe_float(_safe_get(sec_80ccd_1b, "deductible_amount", 0))

        # Section 80CCD(2) — Employer NPS contribution
        sec_80ccd_2 = _safe_get(chapter_vi_a, "section_80CCD_2", {})
        employer_nps = _safe_float(_safe_get(sec_80ccd_2, "deductible_amount", 0))

        # Section 80D — Medical insurance
        sec_80d = _safe_get(chapter_vi_a, "section_80D", {})
        self_premium = _safe_float(_safe_get(sec_80d, "medical_insurance_premium_self", 0))
        parents_premium = _safe_float(_safe_get(sec_80d, "medical_insurance_premium_parents", 0))

        # Section 80E — Education loan
        sec_80e = _safe_get(chapter_vi_a, "section_80E", {})
        education_loan = _safe_float(_safe_get(sec_80e, "deductible_amount", 0))

        # Section 80G — Donations
        sec_80g = _safe_get(chapter_vi_a, "section_80G", {})
        donations_100 = _safe_float(_safe_get(sec_80g, "deductible_amount", 0))

        # Section 80TTA
        sec_80tta = _safe_get(chapter_vi_a, "section_80TTA", {})
        savings_interest_ded = _safe_float(_safe_get(sec_80tta, "deductible_amount", 0))

        # Section 80EE — Home loan interest deduction
        sec_80ee = _safe_get(chapter_vi_a, "section_80EE", {})
        home_loan_interest = _safe_float(_safe_get(sec_80ee, "deductible_amount", 0))

        # Infer deductions from totals if individual fields are empty
        total_deductions_reported = _safe_float(_safe_get(chapter_vi_a, "total_deductions", 0))
        computed_sum = (
            sec_80c_total + nps_additional + employer_nps + self_premium
            + parents_premium + education_loan + donations_100 + savings_interest_ded
            + home_loan_interest
        )

        if computed_sum == 0 and total_deductions_reported > 0:
            # Total available but not the breakdown — estimate from total
            epf = min(total_deductions_reported, 150000)
            remaining = total_deductions_reported - epf
            if remaining > 0:
                nps_additional = min(remaining, 50000)

        # Also try to infer from gross_total_income vs total_taxable_income
        if computed_sum == 0 and total_deductions_reported == 0:
            gross_total_income = _safe_float(_safe_get(part_b, "gross_total_income", 0))
            total_taxable_income = _safe_float(_safe_get(part_b, "total_taxable_income", 0))
            if gross_total_income > 0 and total_taxable_income > 0:
                implied_deductions = gross_total_income - total_taxable_income
                if implied_deductions > 0:
                    log.info(f"  Inferred Chapter VI-A total: ₹{implied_deductions:,.0f}")
                    epf = min(implied_deductions, 150000)
                    remaining = implied_deductions - epf
                    if remaining > 0:
                        nps_additional = min(remaining, 50000)
                        remaining -= nps_additional
                    if remaining > 0:
                        employer_nps = remaining

        # If employer NPS (80CCD(2)) found, keep it separate — it has its own limit
        # and is allowed under both regimes. Only fall back to nps_additional if
        # we couldn't distinguish the two (e.g., total-only inference above).
        # Do NOT merge employer_nps into nps_additional.

        return Deductions(
            epf_contribution=epf,
            ppf_contribution=0.0,
            elss_investment=0.0,
            life_insurance=0.0,
            nsc=0.0,
            tuition_fees=0.0,
            home_loan_principal=0.0,
            sukanya_samriddhi=0.0,
            tax_saver_fd=0.0,
            nps_additional=nps_additional,
            employer_nps_80ccd2=employer_nps,
            self_premium=self_premium,
            parents_premium=parents_premium,
            education_loan_interest=education_loan,
            donations_100_pct=donations_100,
            donations_50_pct=0.0,
            savings_interest_deduction=savings_interest_ded,
            home_loan_interest=home_loan_interest,
        )

    def _map_personal_info(self, result) -> Form16PersonalInfo:
        """Map text parser result to Form16PersonalInfo dataclass."""
        form16 = _safe_get(result, "form16", {})
        part_a = _safe_get(form16, "part_a", {})

        employer = _safe_get(part_a, "employer", {})
        employee = _safe_get(part_a, "employee", {})
        period = _safe_get(part_a, "period_of_employment", {})

        return Form16PersonalInfo(
            employee_name=_safe_get(employee, "name", "") or "",
            employee_pan=_safe_get(employee, "pan", "") or "",
            employee_address=_safe_get(employee, "address", "") or "",
            employee_dob=_safe_get(employee, "dob", "") or "",
            employer_name=_safe_get(employer, "name", "") or "",
            employer_address=_safe_get(employer, "address", "") or "",
            employer_tan=_safe_get(employer, "tan", "") or "",
            assessment_year=_safe_get(part_a, "assessment_year", "") or "",
            period_from=_safe_get(period, "from", "") or "",
            period_to=_safe_get(period, "to", "") or "",
        )

    def _compute_confidence(self, result) -> float:
        """Compute extraction confidence from the parsed result.

        Confidence is based on how many key fields were successfully extracted.
        """
        form16 = _safe_get(result, "form16", {})
        part_a = _safe_get(form16, "part_a", {})
        part_b = _safe_get(form16, "part_b", {})

        key_fields_present = 0
        total_key_fields = 7

        # Part A fields
        employer = _safe_get(part_a, "employer", {})
        if _safe_get(employer, "name", ""):
            key_fields_present += 1
        if _safe_get(employer, "tan", ""):
            key_fields_present += 1

        quarterly_tds = _safe_get(part_a, "quarterly_tds_summary", {})
        total_tds = _safe_get(quarterly_tds, "total_tds", {})
        if _safe_float(_safe_get(total_tds, "deducted", 0)) > 0:
            key_fields_present += 1

        # Part B fields
        gross_salary = _safe_get(part_b, "gross_salary", {})
        if _safe_float(_safe_get(gross_salary, "total", 0)) > 0:
            key_fields_present += 1

        sec16 = _safe_get(part_b, "deductions_under_section_16", {})
        if _safe_float(_safe_get(sec16, "standard_deduction", 0)) > 0:
            key_fields_present += 1

        if _safe_float(_safe_get(part_b, "income_chargeable_under_salaries", 0)) > 0:
            key_fields_present += 1

        if _safe_float(_safe_get(part_b, "total_taxable_income", 0)) > 0:
            key_fields_present += 1

        # Scale: 7/7 → 0.95, 6/7 → 0.85, 5/7 → 0.75, etc.
        confidence = 0.55 + (key_fields_present / total_key_fields) * 0.40
        return round(min(confidence, 0.95), 2)

    def _consolidate(self, results: list[Form16Result]) -> Form16Result:
        """Consolidate multiple Form 16 results for multi-employer scenarios.

        Combines gross salary and TDS from all employers. Deductions are
        taken from the last employer (typically the one that claimed them).
        """
        combined_salary = SalaryIncome(
            employer_name=" + ".join(r.salary.employer_name for r in results if r.salary.employer_name),
            employer_tan=results[0].salary.employer_tan,
            assessment_year=results[0].salary.assessment_year,
            gross_salary=sum(r.salary.gross_salary for r in results),
            perquisites=sum(r.salary.perquisites for r in results),
            profits_in_lieu=sum(r.salary.profits_in_lieu for r in results),
            hra_exemption=sum(r.salary.hra_exemption for r in results),
            lta_exemption=sum(r.salary.lta_exemption for r in results),
            other_exemptions=sum(r.salary.other_exemptions for r in results),
            standard_deduction=max(r.salary.standard_deduction for r in results),
            professional_tax=sum(r.salary.professional_tax for r in results),
            entertainment_allowance=sum(r.salary.entertainment_allowance for r in results),
            tds_deducted=sum(r.salary.tds_deducted for r in results),
            tds_deposited=sum(r.salary.tds_deposited for r in results),
        )

        # Deductions: use the employer with the highest 80C claim
        # (typically the last employer consolidates all deductions)
        best_deductions = max(results, key=lambda r: r.deductions.sec_80c_total)

        # Average confidence weighted by salary proportion
        total_salary = combined_salary.gross_salary or 1
        avg_confidence = sum(
            r.confidence * (r.salary.gross_salary / total_salary)
            for r in results
        )

        log.info(
            f"Consolidated {len(results)} Form 16s: "
            f"combined salary=₹{combined_salary.gross_salary:,.0f}, "
            f"combined TDS=₹{combined_salary.tds_deducted:,.0f}"
        )

        return Form16Result(
            salary=combined_salary,
            deductions=best_deductions.deductions,
            confidence=avg_confidence,
            personal_info=results[0].personal_info,  # Use first employer's personal info
        )


def _safe_get(data, key: str, default=None):
    """Safely get a nested key from a dict-like object."""
    if data is None:
        return default
    if isinstance(data, dict):
        return data.get(key, default)
    return getattr(data, key, default)


def _safe_float(val) -> float:
    """Convert to float safely, defaulting to 0.0."""
    if val is None:
        return 0.0
    try:
        return float(val)
    except (ValueError, TypeError):
        return 0.0
