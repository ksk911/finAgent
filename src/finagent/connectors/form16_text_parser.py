"""Text-based Form 16 Part B parser using regex patterns.

Extracts salary, deduction, and tax computation fields from raw PDF text
using CBDT-prescribed row numbering and known label patterns. Replaces
the Form16x library dependency for Part B extraction.

The output dict matches the Form16x JSON shape consumed by
Form16Connector._map_salary() and _map_deductions().
"""
import logging
import re
from pathlib import Path

log = logging.getLogger("finagent.connector.form16_text")

# ---------------------------------------------------------------------------
# Indian number parsing
# ---------------------------------------------------------------------------

# Matches Indian-format numbers: 18,00,000.00 or 1,50,000 or 75000 or 0.00
_INDIAN_NUM_RE = re.compile(
    r"[\u20b9₹]?\s*"  # optional rupee symbol
    r"(\d{1,2}(?:,\d{2})*(?:,\d{3})|\d{1,3}(?:,\d{2})*(?:,\d{3})|\d+)"
    r"(?:\.(\d{1,2}))?"
)


def _parse_indian_number(text: str) -> float:
    """Parse an Indian-formatted number string to float.

    Handles: 18,00,000  |  1,50,000.00  |  75000  |  ₹ 18,00,000
    Returns 0.0 if no number found.
    """
    if not text:
        return 0.0
    text = text.strip()
    m = _INDIAN_NUM_RE.search(text)
    if not m:
        return 0.0
    integer_part = m.group(1).replace(",", "")
    decimal_part = m.group(2) or "0"
    try:
        return float(f"{integer_part}.{decimal_part}")
    except ValueError:
        return 0.0


def _find_amount_near_label(text: str, pattern: str, flags: int = re.IGNORECASE) -> float:
    """Find a numeric amount near (same line or next line) a label pattern.

    Searches for the label, then looks for the last number on that line
    or the first number on the next line. Only considers numbers that look
    like monetary amounts (at least 3 digits or have commas).
    If the line explicitly shows "0.00" or "0" as the amount, returns 0.0.
    """
    lines = text.split("\n")
    compiled = re.compile(pattern, flags)

    # Amount regex: only match numbers that look like money amounts
    # At minimum, a standalone number ≥ 3 digits or any number with commas
    amount_re = re.compile(
        r"[\u20b9₹]?\s*"
        r"(\d{1,2}(?:,\d{2})*(?:,\d{3})|\d{1,3}(?:,\d{2})*(?:,\d{3})|\d{3,})"
        r"(?:\.(\d{1,2}))?"
    )

    # Zero amount pattern: matches 0, 0.00, 0.0 at end of line or standalone
    zero_re = re.compile(r"\b0(?:\.0{1,2})?\s*$")

    for i, line in enumerate(lines):
        if compiled.search(line):
            match_obj = compiled.search(line)
            after_label = line[match_obj.end():]

            # Check if the amount after label is explicitly zero
            after_stripped = after_label.strip()
            if zero_re.search(after_stripped):
                return 0.0

            # Find all monetary numbers after the label on this line
            numbers = amount_re.findall(after_label)
            if numbers:
                # Take the last number on the line (typically the amount)
                integer_part = numbers[-1][0].replace(",", "")
                decimal_part = numbers[-1][1] or "0"
                val = float(f"{integer_part}.{decimal_part}")
                if val > 0:
                    return val

            # Also check the full line for numbers (label might be at end)
            numbers = amount_re.findall(line)
            if numbers:
                integer_part = numbers[-1][0].replace(",", "")
                decimal_part = numbers[-1][1] or "0"
                val = float(f"{integer_part}.{decimal_part}")
                if val > 0:
                    return val

            # Check next line
            if i + 1 < len(lines):
                next_line = lines[i + 1]
                numbers = amount_re.findall(next_line)
                if numbers:
                    integer_part = numbers[0][0].replace(",", "")
                    decimal_part = numbers[0][1] or "0"
                    val = float(f"{integer_part}.{decimal_part}")
                    if val > 0:
                        return val
    return 0.0


def _find_amount_with_context(
    text: str, pattern: str, context_pattern: str | None = None, flags: int = re.IGNORECASE
) -> float:
    """Find amount near a label, optionally within a context section."""
    if context_pattern:
        # First find the context section, then search within it
        context_re = re.compile(context_pattern, flags)
        m = context_re.search(text)
        if m:
            # Search in a window after the context match
            start = m.start()
            window = text[start : start + 2000]
            return _find_amount_near_label(window, pattern, flags)
    return _find_amount_near_label(text, pattern, flags)


def _find_amount_after_multiline_label(text: str, pattern: str, flags: int = re.IGNORECASE) -> float:
    """Find amount when label spans multiple lines.

    In CBDT Form 16, labels sometimes span 2 lines and the amount appears
    on the next line after the label ends. E.g.:
        Line N:   "Value of perquisites under section 17(2) (as per Form No. 12BA,"
        Line N+1: "(b) 3489518.00"

    This function finds the label, then searches the next 2 lines for an amount.
    """
    lines = text.split("\n")
    compiled = re.compile(pattern, flags)

    amount_re = re.compile(
        r"(\d{1,2}(?:,\d{2})*(?:,\d{3})|\d{1,3}(?:,\d{2})*(?:,\d{3})|\d{3,})"
        r"(?:\.(\d{1,2}))?"
    )
    zero_re = re.compile(r"^\s*\([a-z]\)\s*0(?:\.0{1,2})?\s*$")

    for i, line in enumerate(lines):
        if compiled.search(line):
            # Check next 2 lines for an amount
            for offset in range(1, 3):
                if i + offset >= len(lines):
                    break
                next_line = lines[i + offset]
                # Check for explicit zero
                if zero_re.match(next_line):
                    return 0.0
                numbers = amount_re.findall(next_line)
                if numbers:
                    # Take first non-zero number
                    for num in numbers:
                        integer_part = num[0].replace(",", "")
                        decimal_part = num[1] or "0"
                        val = float(f"{integer_part}.{decimal_part}")
                        if val > 0:
                            return val
    return 0.0


def _find_amount_before_label(text: str, pattern: str, flags: int = re.IGNORECASE) -> float:
    """Find amount on the line BEFORE or same line as the label.

    In CBDT Form 16 extracted text, sometimes the amount line comes before
    the label line due to column-based PDF extraction. E.g.:
        Line N:   "(f) 357978.00 357978.00"
        Line N+1: "scheme under section 80CCD (2)"

    This function finds the label, then checks the previous line for amounts.
    """
    lines = text.split("\n")
    compiled = re.compile(pattern, flags)

    amount_re = re.compile(
        r"(\d{1,2}(?:,\d{2})*(?:,\d{3})|\d{1,3}(?:,\d{2})*(?:,\d{3})|\d{3,})"
        r"(?:\.(\d{1,2}))?"
    )

    for i, line in enumerate(lines):
        if compiled.search(line):
            # Check same line first
            numbers = amount_re.findall(line)
            if numbers:
                integer_part = numbers[-1][0].replace(",", "")
                decimal_part = numbers[-1][1] or "0"
                val = float(f"{integer_part}.{decimal_part}")
                if val > 0:
                    return val

            # Check previous line
            if i > 0:
                prev_line = lines[i - 1]
                numbers = amount_re.findall(prev_line)
                if numbers:
                    # Take the last number (typically the deductible amount)
                    integer_part = numbers[-1][0].replace(",", "")
                    decimal_part = numbers[-1][1] or "0"
                    val = float(f"{integer_part}.{decimal_part}")
                    if val > 0:
                        return val
    return 0.0


# ---------------------------------------------------------------------------
# Part A extraction helpers
# ---------------------------------------------------------------------------

def _extract_employer_name(text: str) -> str:
    """Extract employer name from Part A text."""
    lines = text.split("\n")

    # Strategy 1: "Name and Address of the Employer: COMPANY NAME" (Form 12BA style)
    for line in lines:
        m = re.search(r"Name\s+(?:and\s+Address\s+)?of\s+(?:the\s+)?Employer\s*:\s*(.+)", line, re.IGNORECASE)
        if m:
            name = m.group(1).strip()
            # Remove trailing address/noise but keep company name
            name = name.split("\n")[0].strip()
            name = re.sub(r"\s+\d{2}/\d{2}/\d{4}.*$", "", name)
            if len(name) > 3 and "employee" not in name.lower() and "specified" not in name.lower():
                return name

    # Strategy 2: Look for the line AFTER "Name and address of the Employer..." header
    # In CBDT format, the employer name is on the next non-empty line
    for i, line in enumerate(lines):
        if re.search(r"Name\s+and\s+address\s+of\s+the\s+Employer", line, re.IGNORECASE):
            # Check next few lines for a company name (all caps, contains PVT/LTD/CORP)
            for j in range(i + 1, min(i + 5, len(lines))):
                candidate = lines[j].strip()
                if re.search(r"(PVT|LTD|LIMITED|PRIVATE|CORP|INC|TECHNOLOGIES|CENTRE|CENTER|SOLUTIONS|SERVICES|SYSTEMS)", candidate, re.IGNORECASE):
                    # Clean up: take the company name part
                    # Remove address parts (lines starting with numbers or containing PIN codes)
                    candidate = re.sub(r"\s*\d{6,}.*$", "", candidate)
                    candidate = re.sub(r"\s*-\s*\d{6}.*$", "", candidate)
                    if len(candidate) > 3:
                        return candidate.strip()

    # Strategy 3: Simple "Employer Name: ..." or "Employer: ..."
    patterns = [
        r"(?:Employer\s+Name)\s*[:\-]?\s*(.+)",
        r"(?:Employer)\s*[:\-]\s*(.+)",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            name = m.group(1).strip().split("\n")[0].strip()
            name = re.sub(r"\s+\d{2}/\d{2}/\d{4}.*$", "", name)
            if len(name) > 3:
                return name
    return ""


def _extract_tan(text: str) -> str:
    """Extract TAN (Tax Deduction Account Number) — 10 chars: 4 alpha + 5 digits + 1 alpha."""
    m = re.search(r"\b([A-Z]{4}\d{5}[A-Z])\b", text)
    return m.group(1) if m else ""


def _extract_assessment_year(text: str) -> str:
    """Extract assessment year like '2026-27' or '2025-26'."""
    patterns = [
        r"[Aa]ssessment\s+[Yy]ear\s*[:\-]?\s*(\d{4})\s*[-–]\s*(\d{2,4})",
        r"A\.?\s*Y\.?\s*[:\-]?\s*(\d{4})\s*[-–]\s*(\d{2,4})",
        r"(\d{4})\s*[-–]\s*(\d{2,4})\s*(?:assessment|A\.?Y\.?)",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            start_year = m.group(1)
            end_year = m.group(2)
            if len(end_year) == 2:
                end_year = start_year[:2] + end_year
            return f"{start_year}-{end_year[2:]}"

    # Fallback: look for a year pattern near "Period with the Employer" context
    # In TRACES format: "2022-23  01-Apr-2021  31-Mar-2022"
    m = re.search(r"(\d{4})\s*[-–]\s*(\d{2})\s+\d{2}-[A-Za-z]{3}-\d{4}", text)
    if m:
        return f"{m.group(1)}-{m.group(2)}"

    return ""


def _extract_employer_address(text: str) -> str:
    """Extract employer address from Part A text.

    In CBDT format, the address follows the employer name line(s)
    until the next labelled field (TAN, PAN, Employee, etc.).
    """
    lines = text.split("\n")

    # Find the "Name and address of the Employer" section
    start_idx = -1
    for i, line in enumerate(lines):
        if re.search(r"Name\s+(?:and\s+[Aa]ddress\s+)?of\s+(?:the\s+)?[Ee]mployer", line, re.IGNORECASE):
            start_idx = i
            break

    if start_idx < 0:
        return ""

    # Collect address lines after employer name until a label/header appears
    address_parts: list[str] = []
    # Skip the header line itself; if name is on same line, skip it
    for j in range(start_idx + 1, min(start_idx + 10, len(lines))):
        candidate = lines[j].strip()
        if not candidate:
            continue
        # Stop at known next-section markers
        if re.search(
            r"^(TAN|PAN|Name\s+(?:and|of)|Employee|Assessment|Period|Certificate|CIT)",
            candidate, re.IGNORECASE
        ):
            break
        # Skip if it looks like the company name (already captured)
        if re.search(r"(PVT|LTD|LIMITED|PRIVATE|CORP|INC|TECHNOLOGIES|SOLUTIONS|SERVICES|SYSTEMS)", candidate, re.IGNORECASE):
            continue
        # Address lines: contain numbers, commas, PIN codes, or known locality words
        if re.search(r"\d|,|road|street|nagar|lane|floor|block|sector|phase|plot|city|town|dist|state|pin", candidate, re.IGNORECASE):
            address_parts.append(candidate)

    return ", ".join(address_parts) if address_parts else ""


def _extract_employee_address(text: str) -> str:
    """Extract employee address from Part A text.

    In CBDT format, the address may appear after the employee name line
    (within the "Name and Address of the Employee" section).
    """
    lines = text.split("\n")

    start_idx = -1
    for i, line in enumerate(lines):
        if re.search(r"Name\s+(?:and\s+[Aa]ddress\s+)?of\s+(?:the\s+)?[Ee]mployee", line, re.IGNORECASE):
            start_idx = i
            break

    if start_idx < 0:
        return ""

    # Collect address lines after employee name until a label/header appears
    address_parts: list[str] = []
    # Skip the name line and possibly the name itself on the next line
    name_skipped = False
    for j in range(start_idx + 1, min(start_idx + 8, len(lines))):
        candidate = lines[j].strip()
        if not candidate:
            continue
        # Stop at known next-section markers
        if re.search(
            r"^(TAN|PAN|Assessment|Period|Summary|Quarter|Certificate|CIT|Employer|Gross)",
            candidate, re.IGNORECASE
        ):
            break
        # First non-empty line is likely the name — skip it
        if not name_skipped and re.match(r"^[A-Za-z\s\.\-]+$", candidate) and len(candidate) > 2:
            name_skipped = True
            continue
        # Address lines contain numbers, commas, PIN codes, or locality words
        if re.search(r"\d|,|road|street|nagar|lane|floor|block|sector|phase|plot|city|town|dist|state|pin|-", candidate, re.IGNORECASE):
            address_parts.append(candidate)

    return ", ".join(address_parts) if address_parts else ""


def _extract_employment_period(text: str) -> tuple[str, str]:
    """Extract period of employment (from date, to date) from Part A.

    Returns:
        Tuple of (from_date, to_date) as strings. Dates may be in
        DD/MM/YYYY, DD-Mon-YYYY, or similar formats.
    """
    # Pattern 1: "Period with the Employer  From DD/MM/YYYY To DD/MM/YYYY"
    m = re.search(
        r"[Pp]eriod\s+(?:with|of|for)\s+(?:the\s+)?[Ee]mployer.*?"
        r"[Ff]rom\s*[:\-]?\s*(\d{1,2}[/-]\w{2,9}[/-]\d{2,4})\s+"
        r"[Tt]o\s*[:\-]?\s*(\d{1,2}[/-]\w{2,9}[/-]\d{2,4})",
        text, re.IGNORECASE
    )
    if m:
        return m.group(1), m.group(2)

    # Pattern 2: "From: DD-Mon-YYYY  To: DD-Mon-YYYY" near "Period"
    m = re.search(
        r"[Ff]rom\s*[:\-]?\s*(\d{1,2}-[A-Za-z]{3}-\d{4})\s+[Tt]o\s*[:\-]?\s*(\d{1,2}-[A-Za-z]{3}-\d{4})",
        text
    )
    if m:
        return m.group(1), m.group(2)

    # Pattern 3: Two dates on same line near "Period" — DD/MM/YYYY  DD/MM/YYYY
    m = re.search(
        r"[Pp]eriod.*?(\d{2}/\d{2}/\d{4})\s+(\d{2}/\d{2}/\d{4})",
        text
    )
    if m:
        return m.group(1), m.group(2)

    return "", ""


def _extract_employee_dob(text: str) -> str:
    """Extract employee date of birth from Part A text (if present).

    Some TRACES-generated Form 16s include DOB. Not all formats have it.
    """
    patterns = [
        r"[Dd]ate\s+of\s+[Bb]irth\s*[:\-]?\s*(\d{1,2}[/-]\w{2,9}[/-]\d{2,4})",
        r"DOB\s*[:\-]?\s*(\d{1,2}[/-]\w{2,9}[/-]\d{2,4})",
        r"D\.O\.B\.?\s*[:\-]?\s*(\d{1,2}[/-]\w{2,9}[/-]\d{2,4})",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return m.group(1)
    return ""


def _extract_employee_name(text: str) -> str:

    """Extract employee name from Part A text."""
    lines = text.split("\n")

    # Strategy 1: "Name and Address of the Employee: EMPLOYEE NAME"
    for line in lines:
        m = re.search(
            r"Name\s+(?:and\s+Address\s+)?of\s+(?:the\s+)?Employee\s*:\s*(.+)",
            line, re.IGNORECASE
        )
        if m:
            name = m.group(1).strip().split("\n")[0].strip()
            # Remove trailing PAN or date patterns
            name = re.sub(r"\s+[A-Z]{5}\d{4}[A-Z]\s*$", "", name)
            name = re.sub(r"\s+\d{2}/\d{2}/\d{4}.*$", "", name)
            if len(name) > 1 and "employer" not in name.lower():
                return name

    # Strategy 2: Look for the line AFTER "Name and address of the Employee" header
    for i, line in enumerate(lines):
        if re.search(r"Name\s+(?:and\s+[Aa]ddress\s+)?of\s+(?:the\s+)?[Ee]mployee", line, re.IGNORECASE):
            for j in range(i + 1, min(i + 4, len(lines))):
                candidate = lines[j].strip()
                # Skip if it's a label line, empty, or looks like a field header
                if not candidate or re.match(r"^(PAN|TAN|Name|Address|\(|[0-9])", candidate):
                    continue
                # A name should be mostly alphabetic characters
                if len(candidate) > 2 and re.match(r"^[A-Za-z\s\.\-]+$", candidate):
                    return candidate

    # Strategy 3: "Employee Name: ..." pattern
    patterns = [
        r"Employee\s+Name\s*[:\-]\s*(.+)",
        r"Employee\s*[:\-]\s*(.+)",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            name = m.group(1).strip().split("\n")[0].strip()
            name = re.sub(r"\s+[A-Z]{5}\d{4}[A-Z]\s*$", "", name)
            if len(name) > 1:
                return name

    return ""


def _extract_pan(text: str) -> str:
    """Extract PAN (Permanent Account Number) of employee — 10 chars: 5 alpha + 4 digits + 1 alpha.

    PAN format: ABCDE1234F (letter-letter-letter-letter-letter-digit-digit-digit-digit-letter).
    The 4th character indicates taxpayer type (P for individual).
    """
    # Look for PAN near employee context first
    patterns = [
        r"PAN\s+(?:of\s+(?:the\s+)?)?[Ee]mployee\s*[:\-]?\s*([A-Z]{5}\d{4}[A-Z])",
        r"Employee.*?PAN\s*[:\-]?\s*([A-Z]{5}\d{4}[A-Z])",
        r"PAN\s*[:\-]?\s*([A-Z]{5}\d{4}[A-Z])",
    ]
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            return m.group(1)

    # Fallback: find all PANs in the text (exclude TANs which have digits at pos 5-9)
    # PAN: AAAAA0000A (5 letters, 4 digits, 1 letter)
    # TAN: AAAA00000A (4 letters, 5 digits, 1 letter)
    all_pans = re.findall(r"\b([A-Z]{5}\d{4}[A-Z])\b", text)
    # Filter: 4th char should be P (individual), C (company), H (HUF), etc.
    # For employee PAN, 4th char is typically P (person)
    employee_pans = [p for p in all_pans if p[3] == "P"]
    if employee_pans:
        return employee_pans[0]
    # Return first PAN-format match if no P-type found
    if all_pans:
        return all_pans[0]

    return ""


def _extract_quarterly_tds(text: str) -> list[dict]:
    """Extract quarterly TDS summary table (Q1-Q4).

    TRACES/CBDT Form 16 Part A has a table with columns:
    Quarter | Receipt No | Amount Paid/Credited | Tax Deducted | Tax Deposited

    Returns a list of up to 4 dicts, each with:
        {"quarter": "Q1", "amount_paid": float, "tds_deducted": float, "tds_deposited": float}
    """
    lines = text.split("\n")
    quarters: list[dict] = []

    amount_re = re.compile(
        r"(\d{1,2}(?:,\d{2})*(?:,\d{3})|\d{1,3}(?:,\d{2})*(?:,\d{3})|\d{3,})"
        r"(?:\.(\d{1,2}))?"
    )

    # Strategy 1: Look for lines containing Q1/Q2/Q3/Q4 labels with amounts
    quarter_patterns = [
        (r"\bQ\s*1\b|1st\s+[Qq]uarter|Apr.*?Jun|Quarter\s*1", "Q1"),
        (r"\bQ\s*2\b|2nd\s+[Qq]uarter|Jul.*?Sep|Quarter\s*2", "Q2"),
        (r"\bQ\s*3\b|3rd\s+[Qq]uarter|Oct.*?Dec|Quarter\s*3", "Q3"),
        (r"\bQ\s*4\b|4th\s+[Qq]uarter|Jan.*?Mar|Quarter\s*4", "Q4"),
    ]

    for q_pattern, q_label in quarter_patterns:
        for line in lines:
            if re.search(q_pattern, line, re.IGNORECASE):
                numbers = amount_re.findall(line)
                if len(numbers) >= 3:
                    # Parse amounts: paid, deducted, deposited
                    paid_int = numbers[-3][0].replace(",", "")
                    paid_dec = numbers[-3][1] or "0"
                    ded_int = numbers[-2][0].replace(",", "")
                    ded_dec = numbers[-2][1] or "0"
                    dep_int = numbers[-1][0].replace(",", "")
                    dep_dec = numbers[-1][1] or "0"
                    quarters.append({
                        "quarter": q_label,
                        "amount_paid": float(f"{paid_int}.{paid_dec}"),
                        "tds_deducted": float(f"{ded_int}.{ded_dec}"),
                        "tds_deposited": float(f"{dep_int}.{dep_dec}"),
                    })
                    break  # Found this quarter, move to next
                elif len(numbers) >= 2:
                    # Might be just deducted, deposited
                    ded_int = numbers[-2][0].replace(",", "")
                    ded_dec = numbers[-2][1] or "0"
                    dep_int = numbers[-1][0].replace(",", "")
                    dep_dec = numbers[-1][1] or "0"
                    quarters.append({
                        "quarter": q_label,
                        "amount_paid": 0.0,
                        "tds_deducted": float(f"{ded_int}.{ded_dec}"),
                        "tds_deposited": float(f"{dep_int}.{dep_dec}"),
                    })
                    break

    if quarters:
        return quarters

    # Strategy 2: Look for structured table rows after "Summary of tax deducted"
    # TRACES format: rows with dates like "01-Apr-2025" to "30-Jun-2025" per quarter
    in_summary_section = False
    date_row_re = re.compile(
        r"(\d{2}-[A-Za-z]{3}-\d{4})\s+(?:to\s+)?(\d{2}-[A-Za-z]{3}-\d{4})"
    )

    for i, line in enumerate(lines):
        if re.search(r"[Ss]ummary\s+of\s+[Tt]ax\s+[Dd]educted", line, re.IGNORECASE):
            in_summary_section = True
            continue
        if in_summary_section:
            # Stop at end of table
            if re.search(r"[Vv]erification|Part\s*B|[Ss]ignature|I,\s", line, re.IGNORECASE):
                break
            dm = date_row_re.search(line)
            if dm:
                numbers = amount_re.findall(line[dm.end():])
                if len(numbers) >= 2:
                    q_idx = len(quarters) + 1
                    ded_int = numbers[-2][0].replace(",", "")
                    ded_dec = numbers[-2][1] or "0"
                    dep_int = numbers[-1][0].replace(",", "")
                    dep_dec = numbers[-1][1] or "0"
                    paid = 0.0
                    if len(numbers) >= 3:
                        paid_int = numbers[-3][0].replace(",", "")
                        paid_dec = numbers[-3][1] or "0"
                        paid = float(f"{paid_int}.{paid_dec}")
                    quarters.append({
                        "quarter": f"Q{q_idx}",
                        "amount_paid": paid,
                        "tds_deducted": float(f"{ded_int}.{ded_dec}"),
                        "tds_deposited": float(f"{dep_int}.{dep_dec}"),
                    })

    return quarters


def _extract_total_tds(text: str) -> tuple[float, float]:
    """Extract total TDS deducted and deposited from Part A."""
    deducted = 0.0
    deposited = 0.0

    # Strategy 1: Look for "Total (Rs.)" line with multiple amounts
    # Pattern: "Total (Rs.) 10280663.00 2899246.00 2899246.00"
    # where: paid/credited, deducted, deposited
    lines = text.split("\n")
    amount_re = re.compile(
        r"(\d{1,2}(?:,\d{2})*(?:,\d{3})|\d{1,3}(?:,\d{2})*(?:,\d{3})|\d{3,})"
        r"(?:\.(\d{1,2}))?"
    )

    for line in lines:
        if re.search(r"[Tt]otal\s*\([Rr][Ss]\.?\)", line):
            numbers = amount_re.findall(line)
            if len(numbers) >= 3:
                # Format: paid/credited, deducted, deposited
                ded_int = numbers[1][0].replace(",", "")
                ded_dec = numbers[1][1] or "0"
                deducted = float(f"{ded_int}.{ded_dec}")

                dep_int = numbers[2][0].replace(",", "")
                dep_dec = numbers[2][1] or "0"
                deposited = float(f"{dep_int}.{dep_dec}")
                return deducted, deposited
            elif len(numbers) == 1:
                # Single amount — likely just the total TDS
                val_int = numbers[0][0].replace(",", "")
                val_dec = numbers[0][1] or "0"
                val = float(f"{val_int}.{val_dec}")
                if val > 0 and deducted == 0:
                    deducted = val
                    deposited = val

    # Strategy 2: Look for explicit "Total Tax Deducted" / "Total Tax Deposited" labels
    patterns_deducted = [
        r"[Tt]otal\s+[Tt]ax\s+[Dd]educted\s*[:\-]?\s*",
        r"[Tt]otal.*[Dd]educted",
    ]
    patterns_deposited = [
        r"[Tt]otal\s+[Tt]ax\s+[Dd]eposited\s*[:\-]?\s*",
        r"[Tt]otal.*[Dd]eposited",
    ]

    if deducted == 0.0:
        for pat in patterns_deducted:
            val = _find_amount_near_label(text, pat)
            if val > 0:
                deducted = val
                break

    if deposited == 0.0:
        for pat in patterns_deposited:
            val = _find_amount_near_label(text, pat)
            if val > 0:
                deposited = val
                break

    # Fallback: if deposited not found separately, assume same as deducted
    if deposited == 0.0 and deducted > 0:
        deposited = deducted

    return deducted, deposited


# ---------------------------------------------------------------------------
# Part A comprehensive extraction
# ---------------------------------------------------------------------------

def parse_form16_part_a(text: str) -> dict:
    """Extract all Part A fields from Form 16 raw text.

    Extracts employer info (name, address, TAN), employee info (name, PAN,
    address, DOB), assessment year, period of employment, and quarterly TDS
    summary table (Q1-Q4: amount paid, deducted, deposited).

    Args:
        text: Raw text extracted from Form 16 PDF (all pages concatenated).

    Returns:
        Dict with Part A fields:
        {
            "employer": {"name": str, "address": str, "tan": str},
            "employee": {"name": str, "pan": str, "address": str, "dob": str},
            "assessment_year": str,
            "period_of_employment": {"from": str, "to": str},
            "quarterly_tds": [
                {"quarter": "Q1", "amount_paid": float, "tds_deducted": float, "tds_deposited": float},
                ...
            ],
            "total_tds": {"deducted": float, "deposited": float},
            "extraction_source": "text_parser",
        }
    """
    log.info("Parsing Form 16 Part A from text (%d chars)", len(text))

    # Extract fields from text
    employer_name = _extract_employer_name(text)
    employer_address = _extract_employer_address(text)
    tan = _extract_tan(text)
    employee_name = _extract_employee_name(text)
    employee_address = _extract_employee_address(text)
    employee_dob = _extract_employee_dob(text)
    pan = _extract_pan(text)
    assessment_year = _extract_assessment_year(text)
    period_from, period_to = _extract_employment_period(text)
    quarterly_tds = _extract_quarterly_tds(text)
    tds_deducted, tds_deposited = _extract_total_tds(text)

    # Build result
    result = {
        "employer": {"name": employer_name, "address": employer_address, "tan": tan},
        "employee": {
            "name": employee_name,
            "pan": pan,
            "address": employee_address,
            "dob": employee_dob,
        },
        "assessment_year": assessment_year,
        "period_of_employment": {"from": period_from, "to": period_to},
        "quarterly_tds": quarterly_tds,
        "total_tds": {"deducted": tds_deducted, "deposited": tds_deposited},
        "extraction_source": "text_parser",
    }

    # Determine completeness for logging
    has_employer = bool(employer_name) or bool(tan)
    has_employee = bool(pan)
    has_tds = tds_deducted > 0

    if has_employer and has_employee and has_tds:
        log.info(
            "Part A text extraction complete: employer=%s, tan=%s, pan=%s, "
            "tds_deducted=%.0f, quarters=%d",
            employer_name, tan, pan, tds_deducted, len(quarterly_tds)
        )
    else:
        log.warning(
            "Part A text extraction incomplete: employer=%s, tan=%s, pan=%s, "
            "tds_deducted=%.0f (missing: %s)",
            employer_name, tan, pan, tds_deducted,
            ", ".join(
                f for f, v in [
                    ("employer", has_employer),
                    ("employee_pan", has_employee),
                    ("tds", has_tds),
                ]
                if not v
            ),
        )

    return result


# ---------------------------------------------------------------------------
# Main parser
# ---------------------------------------------------------------------------

def parse_form16_text(text: str) -> dict:
    """Extract all Form 16 Part B fields from raw PDF text.

    Args:
        text: Raw text extracted from Form 16 PDF (all pages concatenated).

    Returns:
        Structured dict matching Form16x JSON shape for backward compatibility
        with Form16Connector._map_salary() and _map_deductions().
    """
    log.info("Parsing Form 16 text (%d chars)", len(text))

    # --- Part A fields (use dedicated Part A parser) ---
    part_a_data = parse_form16_part_a(text)
    employer_name = part_a_data["employer"]["name"]
    employer_address = part_a_data["employer"]["address"]
    tan = part_a_data["employer"]["tan"]
    assessment_year = part_a_data["assessment_year"]
    tds_deducted = part_a_data["total_tds"]["deducted"]
    tds_deposited = part_a_data["total_tds"]["deposited"]
    employee_name = part_a_data["employee"]["name"]
    employee_pan = part_a_data["employee"]["pan"]
    employee_address = part_a_data["employee"]["address"]
    employee_dob = part_a_data["employee"]["dob"]
    period_of_employment = part_a_data["period_of_employment"]
    quarterly_tds = part_a_data["quarterly_tds"]

    # --- Part B: Gross Salary (Row 1) ---
    sec_17_1 = _find_amount_near_label(
        text,
        r"(?:salary\s+(?:as\s+per\s+)?(?:provisions?\s+)?(?:contained\s+in\s+)?(?:section\s+)?17\s*\(\s*1\s*\))|(?:(?:sec(?:tion)?\.?\s*)?17\s*\(\s*1\s*\).*?salary)"
    )
    sec_17_2 = _find_amount_near_label(
        text,
        r"(?:(?:[Vv]alue\s+of\s+)?[Pp]erquisites?\s+(?:u/?s|under)\s+(?:section\s+)?17\s*\(\s*2\s*\))|(?:17\s*\(\s*2\s*\).*?perquisites?)"
    )
    # If 17(2) not found on same line, the amount might be on the next line as "(b) AMOUNT"
    if sec_17_2 == 0.0:
        sec_17_2 = _find_amount_after_multiline_label(
            text,
            r"[Pp]erquisites?\s+(?:under|u/?s)\s+(?:section\s+)?17\s*\(\s*2\s*\)"
        )
    sec_17_3 = _find_amount_near_label(
        text,
        r"(?:[Pp]rofits?\s+in\s+lieu\s+(?:of\s+salary\s+)?(?:u/?s\s+)?(?:section\s+)?17\s*\(\s*3\s*\))|(?:17\s*\(\s*3\s*\).*?profit)"
    )
    # If 17(3) label not found at all in the text, check multiline
    if sec_17_3 == 0.0 and not re.search(r"17\s*\(\s*3\s*\)", text):
        sec_17_3 = _find_amount_after_multiline_label(
            text,
            r"[Pp]rofits?\s+in\s+lieu.*?17\s*\(\s*3\s*\)"
        )

    # Gross salary total — look for "Gross salary" label that's the sum row
    # In CBDT format, it's labeled "(d) Total" under the Gross Salary section
    # Try the explicit "(d) Total" first within the gross salary section
    gross_salary_total = _find_amount_with_context(
        text,
        r"\(\s*d\s*\)\s*[Tt]otal",
        context_pattern=r"[Gg]ross\s+[Ss]alary"
    )
    if gross_salary_total == 0.0:
        gross_salary_total = _find_amount_near_label(text, r"[Gg]ross\s+[Ss]alary")
    # Fallback: sum components
    if gross_salary_total == 0.0:
        gross_salary_total = sec_17_1 + sec_17_2 + sec_17_3

    # --- Part B: Allowances exempt u/s 10 (Row 2) ---
    # For HRA and LTA exemptions, search within the Section 10 context only
    # to avoid picking up salary components from annexures
    hra = _find_amount_with_context(
        text,
        r"(?:[Hh]ouse\s+[Rr]ent\s+[Aa]llowance|HRA|10\s*\(\s*13[Aa]?\s*\))",
        context_pattern=r"[Aa]llowances?\s+(?:to\s+the\s+extent\s+)?[Ee]xempt\s+(?:under|u/?s)\s+(?:[Ss]ection\s+)?10"
    )
    lta = _find_amount_with_context(
        text,
        r"(?:[Tt]ravel\s+(?:concession|assistance)|[Ll]eave\s+[Tt]ravel|10\s*\(\s*5\s*\))",
        context_pattern=r"[Aa]llowances?\s+(?:to\s+the\s+extent\s+)?[Ee]xempt\s+(?:under|u/?s)\s+(?:[Ss]ection\s+)?10"
    )
    total_exemption = _find_amount_near_label(
        text,
        r"[Tt]otal\s+(?:amount\s+of\s+)?[Ee]xemption\s+(?:claimed\s+)?(?:under|u/?s)\s+(?:[Ss]ection\s+)?10"
    )
    if total_exemption == 0.0:
        total_exemption = hra + lta

    # --- Part B: Section 16 deductions (Row 4) ---
    standard_deduction = _find_amount_near_label(
        text,
        r"(?:[Ss]tandard\s+[Dd]eduction|u/?s\s+16\s*\(\s*i?a\s*\)|16\s*\(\s*ia\s*\))"
    )
    entertainment_allowance = _find_amount_near_label(
        text,
        r"(?:[Ee]ntertainment\s+[Aa]llowance|16\s*\(\s*ii\s*\)(?!\s*i))"
    )
    professional_tax = _find_amount_near_label(
        text,
        r"(?:[Pp]rofessional\s+[Tt]ax|[Tt]ax\s+on\s+[Ee]mployment|16\s*\(\s*iii\s*\))"
    )

    # --- Part B: Income chargeable under salaries (Row 5) ---
    income_under_salaries = _find_amount_near_label(
        text,
        r"(?:[Ii]ncome\s+[Cc]hargeable\s+[Uu]nder\s+(?:the\s+)?[Hh]ead\s+.{0,10}[Ss]alaries?)"
    )
    if income_under_salaries == 0.0:
        income_under_salaries = _find_amount_near_label(
            text,
            r"[Ii]ncome\s+[Cc]hargeable\s+under\s+(?:the\s+head\s+)?(?:\"|')?\s*[Ss]alaries"
        )

    # --- Part B: Gross total income (Row 7) ---
    gross_total_income = _find_amount_near_label(
        text,
        r"[Gg]ross\s+[Tt]otal\s+[Ii]ncome"
    )

    # --- Part B: Chapter VI-A deductions (Row 8) ---
    sec_80c_gross = _find_amount_near_label(
        text,
        r"(?:80\s*C\b)(?!C|D)"  # 80C but not 80CCC or 80CCD
    )
    sec_80c_deductible = sec_80c_gross  # often same in Form 16

    sec_80ccc = _find_amount_near_label(text, r"80\s*CCC\b(?!\(|D)")
    sec_80ccd_1 = _find_amount_near_label(text, r"80\s*CCD\s*\(\s*1\s*\)(?!\s*B|b)")
    sec_80ccd_1b = _find_amount_near_label(text, r"80\s*CCD\s*\(\s*1\s*B\s*\)|80\s*CCD\s*\(1B\)")
    sec_80ccd_2 = _find_amount_near_label(text, r"80\s*CCD\s*\(\s*2\s*\)")
    # In CBDT Form 16, 80CCD(2) amount is often on the line before the label
    if sec_80ccd_2 == 0.0:
        sec_80ccd_2 = _find_amount_before_label(text, r"(?:section\s+)?80\s*CCD\s*\(\s*2\s*\)")

    # 80D — medical insurance
    sec_80d_total = _find_amount_near_label(text, r"80\s*D\b")
    sec_80d_self = 0.0
    sec_80d_parents = 0.0
    # Try to split self vs parents
    self_val = _find_amount_near_label(text, r"80\s*D.*?[Ss]elf|[Ss]elf.*?80\s*D|[Mm]edical.*?[Ss]elf")
    parents_val = _find_amount_near_label(text, r"80\s*D.*?[Pp]arent|[Pp]arent.*?80\s*D|[Mm]edical.*?[Pp]arent")
    if self_val > 0 or parents_val > 0:
        sec_80d_self = self_val
        sec_80d_parents = parents_val
    else:
        # All under self if can't split
        sec_80d_self = sec_80d_total

    sec_80e = _find_amount_near_label(text, r"80\s*E\b(?!E)")
    sec_80ee = _find_amount_near_label(text, r"80\s*EE\b(?!A)")
    sec_80g = _find_amount_near_label(text, r"80\s*G\b")
    sec_80tta = _find_amount_near_label(text, r"80\s*TT[AB]\b")

    # Total Chapter VI-A deductions
    total_vi_a = _find_amount_near_label(
        text,
        r"[Aa]ggregate\s+of\s+[Dd]eductible\s+[Aa]mount"
    )
    if total_vi_a == 0.0:
        total_vi_a = _find_amount_near_label(
            text,
            r"[Tt]otal\s+[Dd]eductions?\s+under\s+[Cc]hapter\s+VI"
        )
    if total_vi_a == 0.0:
        # Sum up individual deductions as fallback
        total_vi_a = (
            sec_80c_gross + sec_80ccc + sec_80ccd_1 + sec_80ccd_1b
            + sec_80ccd_2 + sec_80d_total + sec_80e + sec_80ee + sec_80g + sec_80tta
        )

    # --- Part B: Total taxable income (Row 9) ---
    total_taxable_income = _find_amount_near_label(
        text,
        r"[Tt]otal\s+[Tt]axable\s+[Ii]ncome"
    )

    # --- Part B: Tax computation (Rows 10-16) ---
    tax_on_income = _find_amount_near_label(
        text,
        r"(?:[Tt]ax\s+on\s+[Tt]otal\s+[Ii]ncome|[Tt]ax\s+[Pp]ayable\s+(?:on\s+)?[Tt]otal)"
    )
    if tax_on_income == 0.0:
        tax_on_income = _find_amount_near_label(text, r"[Tt]ax\s+[Cc]omputed")

    rebate_87a = _find_amount_near_label(
        text,
        r"(?:[Rr]ebate\s+(?:u/?s\s+)?(?:under\s+(?:section\s+)?)?87\s*A|87\s*A\s*[Rr]ebate)"
    )

    surcharge = _find_amount_near_label(text, r"[Ss]urcharge")

    cess = _find_amount_near_label(
        text,
        r"(?:[Hh]ealth\s+(?:and\s+)?[Ee]ducation\s+[Cc]ess|[Hh]ealth\s+and\s+education\s+cess|[Ee]ducation\s+[Cc]ess)"
    )
    if cess == 0.0:
        # Broader match for cess that's not part of other words
        cess = _find_amount_near_label(text, r"\b[Cc]ess\b(?!\s*ion)")

    relief_89 = _find_amount_near_label(
        text,
        r"(?:[Rr]elief\s+(?:u/?s\s+)?(?:under\s+(?:section\s+)?)?89|89\s*\(\s*1\s*\))"
    )

    net_tax_payable = _find_amount_near_label(
        text,
        r"[Nn]et\s+[Tt]ax\s+[Pp]ayable"
    )

    # --- Build output dict ---
    result = {
        "form16": {
            "part_a": {
                "employer": {
                    "name": employer_name,
                    "address": employer_address,
                    "tan": tan,
                },
                "employee": {
                    "name": employee_name,
                    "pan": employee_pan,
                    "address": employee_address,
                    "dob": employee_dob,
                },
                "assessment_year": assessment_year,
                "period_of_employment": period_of_employment,
                "quarterly_tds_summary": {
                    "quarters": quarterly_tds,
                    "total_tds": {
                        "deducted": tds_deducted,
                        "deposited": tds_deposited,
                    },
                },
            },
            "part_b": {
                "gross_salary": {
                    "section_17_1_salary": sec_17_1,
                    "section_17_2_perquisites": sec_17_2,
                    "section_17_3_profits_in_lieu": sec_17_3,
                    "total": gross_salary_total,
                },
                "allowances_exempt_under_section_10": {
                    "house_rent_allowance": hra,
                    "leave_travel_allowance": lta,
                    "total_exemption": total_exemption,
                },
                "deductions_under_section_16": {
                    "standard_deduction": standard_deduction,
                    "entertainment_allowance": entertainment_allowance,
                    "professional_tax": professional_tax,
                },
                "income_chargeable_under_salaries": income_under_salaries,
                "gross_total_income": gross_total_income,
                "chapter_vi_a_deductions": {
                    "section_80C": {
                        "gross_amount": sec_80c_gross,
                        "deductible_amount": sec_80c_deductible,
                    },
                    "section_80CCC": {
                        "deductible_amount": sec_80ccc,
                    },
                    "section_80CCD_1": {
                        "deductible_amount": sec_80ccd_1,
                    },
                    "section_80CCD_1B": {
                        "deductible_amount": sec_80ccd_1b,
                    },
                    "section_80CCD_2": {
                        "deductible_amount": sec_80ccd_2,
                    },
                    "section_80D": {
                        "medical_insurance_premium_self": sec_80d_self,
                        "medical_insurance_premium_parents": sec_80d_parents,
                        "deductible_amount": sec_80d_total,
                    },
                    "section_80E": {
                        "deductible_amount": sec_80e,
                    },
                    "section_80EE": {
                        "deductible_amount": sec_80ee,
                    },
                    "section_80G": {
                        "deductible_amount": sec_80g,
                    },
                    "section_80TTA": {
                        "deductible_amount": sec_80tta,
                    },
                    "total_deductions": total_vi_a,
                },
                "total_taxable_income": total_taxable_income,
                "tax_computation": {
                    "tax_on_total_income": tax_on_income,
                    "rebate_87a": rebate_87a,
                    "surcharge": surcharge,
                    "health_education_cess": cess,
                    "relief_89": relief_89,
                    "net_tax_payable": net_tax_payable,
                },
            },
        }
    }

    # Log key extracted values
    part_b = result["form16"]["part_b"]
    log.info(
        "Text parser extracted: gross_salary=%.0f, taxable=%.0f, "
        "std_deduction=%.0f, 80C=%.0f, total_vi_a=%.0f",
        part_b["gross_salary"]["total"],
        part_b["total_taxable_income"],
        part_b["deductions_under_section_16"]["standard_deduction"],
        part_b["chapter_vi_a_deductions"]["section_80C"]["gross_amount"],
        part_b["chapter_vi_a_deductions"]["total_deductions"],
    )

    return result


def parse_form16_pdf(file_path: Path, password: str = "") -> dict:
    """Parse Form 16 PDF using hybrid approach: table extraction first, text fallback.

    Strategy:
    1. Extract tables from PDF (structural, reliable for CBDT-format Form 16)
    2. If table extraction yields sufficient data, use it as primary source
    3. Also extract text and run text parser
    4. Merge: table results take priority, text fills gaps (especially Part A)

    This hybrid approach is more resilient to PDF layout variations because
    table extraction uses row/column structure rather than regex on raw text.

    Args:
        file_path: Path to the Form 16 PDF file.
        password: Password for encrypted PDFs (set by employer).

    Returns:
        Structured dict matching Form16x JSON shape.

    Raises:
        ImportError: If pdfplumber is not installed.
        ValueError: If the PDF cannot be opened or contains no extractable text.
    """
    try:
        import pdfplumber
    except ImportError:
        raise ImportError(
            "pdfplumber is required for PDF parsing. "
            "Install it with: pip install pdfplumber"
        )

    from finagent.connectors.form16_table_parser import (
        parse_form16_tables,
        parse_form16_part_a_tables,
        parse_salary_breakup,
    )

    log.info("Opening PDF: %s (password=%s)", file_path.name, "yes" if password else "no")

    parse_path = file_path

    # Handle password-protected PDFs: decrypt first using pypdf
    if password:
        from pypdf import PdfReader, PdfWriter
        import tempfile

        reader = PdfReader(str(file_path))
        if reader.is_encrypted:
            # Try multiple password variants (case-insensitive attempt)
            candidates = [password, password.lower(), password.upper()]
            # Remove duplicates while preserving order
            seen = set()
            candidates = [c for c in candidates if not (c in seen or seen.add(c))]

            decrypted = False
            for candidate in candidates:
                result = reader.decrypt(candidate)
                if result != 0:
                    decrypted = True
                    break

            if not decrypted:
                raise ValueError(
                    "Incorrect PDF password. Please check and try again."
                )

        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)

        tmp = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
        with open(tmp.name, "wb") as f:
            writer.write(f)

        parse_path = Path(tmp.name)
        log.debug("Decrypted PDF saved to: %s", tmp.name)

    # Extract both tables and text from all pages
    all_tables: list[list[list]] = []
    all_text_parts: list[str] = []

    try:
        with pdfplumber.open(parse_path) as pdf:
            for page in pdf.pages:
                # Table extraction
                page_tables = page.extract_tables()
                all_tables.extend(page_tables)

                # Text extraction (for fallback and Part A)
                page_text = page.extract_text() or ""
                all_text_parts.append(page_text)

            full_text = "\n".join(all_text_parts)
    except Exception as e:
        # Detect password-related failures from pdfplumber/pdfminer
        # PdfminerException wraps the inner exception in args[0]
        err_str = (str(e) + repr(e) + type(e).__name__).lower()
        cause_str = ""
        if e.__cause__:
            cause_str = (str(e.__cause__) + type(e.__cause__).__name__).lower()
        if e.args:
            cause_str += "".join(type(a).__name__.lower() for a in e.args if isinstance(a, Exception))
        combined = err_str + cause_str
        if "password" in combined or "encrypt" in combined:
            raise ValueError(
                "This PDF is password-protected. Please provide the correct password and try again."
            ) from e
        raise
    finally:
        # Clean up decrypted temp file
        if parse_path != file_path:
            parse_path.unlink(missing_ok=True)

    if not full_text.strip():
        raise ValueError(
            "No text could be extracted from the PDF. "
            "The file may be image-based (scanned). "
            "Please provide a digitally-generated Form 16 PDF."
        )

    log.info(
        "Extracted %d chars from %d pages, %d tables found",
        len(full_text), len(all_text_parts), len(all_tables),
    )

    # --- Strategy: Table-first, text-fallback ---

    # 1. Try table-based extraction for Part B
    table_result = None
    if all_tables:
        table_result = parse_form16_tables(all_tables)
        if table_result:
            log.info("Table parser succeeded for Part B")
        else:
            log.info("Table parser returned insufficient data, falling back to text")

    # 2. Always run text parser (needed for Part A, and as fallback for Part B)
    text_result = parse_form16_text(full_text)

    # 3. If table extraction failed, use text result directly
    if not table_result:
        log.info("Using text parser result (table extraction unavailable)")
        # Still try to extract salary breakup from tables
        salary_breakup = parse_salary_breakup(all_tables, full_text=full_text)
        if salary_breakup:
            text_result["form16"]["salary_breakup"] = salary_breakup
        return text_result

    # 4. Merge: table Part B takes priority, text fills Part A and gaps
    merged = table_result.copy()

    # Part A always comes from text parser (tables for Part A are less structured)
    # But try table Part A first
    table_part_a = parse_form16_part_a_tables(all_tables)
    text_part_a = text_result["form16"]["part_a"]

    if table_part_a and table_part_a["total_tds"]["deducted"] > 0:
        merged["form16"]["part_a"] = {
            "employer": {
                "name": table_part_a["employer"]["name"] or text_part_a["employer"]["name"],
                "tan": table_part_a["employer"]["tan"] or text_part_a["employer"]["tan"],
            },
            "employee": {
                "name": table_part_a["employee"]["name"] or text_part_a["employee"]["name"],
                "pan": table_part_a["employee"]["pan"] or text_part_a["employee"]["pan"],
            },
            "assessment_year": table_part_a["assessment_year"] or text_part_a["assessment_year"],
            "quarterly_tds_summary": {
                "quarters": table_part_a["quarterly_tds"] or text_part_a["quarterly_tds_summary"]["quarters"],
                "total_tds": table_part_a["total_tds"],
            },
        }
    else:
        # Use text Part A
        merged["form16"]["part_a"] = text_part_a

    # Fill gaps in Part B: if table missed something that text found, use text
    table_b = merged["form16"]["part_b"]
    text_b = text_result["form16"]["part_b"]

    # Fill zero values from text parser if text has them
    if table_b["gross_salary"]["total"] == 0.0 and text_b["gross_salary"]["total"] > 0:
        table_b["gross_salary"] = text_b["gross_salary"]

    if table_b["income_chargeable_under_salaries"] == 0.0 and text_b["income_chargeable_under_salaries"] > 0:
        table_b["income_chargeable_under_salaries"] = text_b["income_chargeable_under_salaries"]

    if table_b["gross_total_income"] == 0.0 and text_b["gross_total_income"] > 0:
        table_b["gross_total_income"] = text_b["gross_total_income"]

    if table_b["total_taxable_income"] == 0.0 and text_b["total_taxable_income"] > 0:
        table_b["total_taxable_income"] = text_b["total_taxable_income"]

    if table_b["tax_computation"]["net_tax_payable"] == 0.0 and text_b["tax_computation"]["net_tax_payable"] > 0:
        table_b["tax_computation"] = text_b["tax_computation"]

    # Chapter VI-A: if table total is 0 but text has it, use text
    if table_b["chapter_vi_a_deductions"]["total_deductions"] == 0.0:
        if text_b["chapter_vi_a_deductions"]["total_deductions"] > 0:
            table_b["chapter_vi_a_deductions"] = text_b["chapter_vi_a_deductions"]

    log.info(
        "Hybrid extraction complete: table=%s, text=fallback. "
        "Gross=%.0f, Taxable=%.0f, Net_Tax=%.0f",
        "primary",
        table_b["gross_salary"]["total"],
        table_b["total_taxable_income"],
        table_b["tax_computation"]["net_tax_payable"],
    )

    # 5. Parse salary breakup from Form 12BA / Annexure
    salary_breakup = parse_salary_breakup(all_tables, full_text=full_text)
    if salary_breakup:
        merged["form16"]["salary_breakup"] = salary_breakup
        log.info("Salary breakup: %d components found", len(salary_breakup))

    return merged
