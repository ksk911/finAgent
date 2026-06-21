"""Table-based Form 16 Part B parser using pdfplumber table extraction.

Extracts salary, deduction, and tax computation fields from PDF tables
using CBDT-mandated row lettering: (a), (b), (c), (d), etc.

This is more reliable than text-regex because it uses structural table
positions rather than hunting for numbers near label patterns. The CBDT
format mandates specific row identifiers which are consistent across
all employers' Form 16 PDFs.

Falls back gracefully: if table extraction fails or produces insufficient
data, the caller should use the text-based parser as fallback.
"""
import logging
import re
from pathlib import Path

log = logging.getLogger("finagent.connector.form16_table")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_number(val: str | None) -> float:
    """Parse a number from a table cell. Handles Indian formatting and None."""
    if not val:
        return 0.0
    val = val.strip()
    if not val or val == "-":
        return 0.0
    # Remove rupee symbol, commas, whitespace
    val = re.sub(r"[₹\u20b9,\s]", "", val)
    # Handle parenthetical negatives: (1234.00) → -1234.00
    neg = False
    if val.startswith("(") and val.endswith(")"):
        val = val[1:-1]
        neg = True
    try:
        result = float(val)
        return -result if neg else result
    except ValueError:
        return 0.0


def _get_cell(row: list, col: int) -> str:
    """Safely get a cell value from a table row."""
    if col < len(row) and row[col]:
        return str(row[col]).strip()
    return ""


def _find_row_by_letter(rows: list[list], letter: str) -> list | None:
    """Find a row that starts with a specific letter marker like (a), (b), etc."""
    pattern = re.compile(rf"^\(?{re.escape(letter)}\)?\.?$", re.IGNORECASE)
    for row in rows:
        first_cell = _get_cell(row, 0)
        if pattern.match(first_cell):
            return row
    return None


def _find_row_by_number(rows: list[list], number: str) -> list | None:
    """Find a row that starts with a number like '1.', '2.', '10.', etc."""
    pattern = re.compile(rf"^{re.escape(number)}\.?$")
    for row in rows:
        first_cell = _get_cell(row, 0)
        if pattern.match(first_cell):
            return row
    return None


def _find_row_by_content(rows: list[list], pattern_str: str) -> list | None:
    """Find a row where any cell matches the pattern."""
    pattern = re.compile(pattern_str, re.IGNORECASE)
    for row in rows:
        for cell in row:
            if cell and pattern.search(str(cell)):
                return row
    return None


def _last_nonzero_amount(row: list) -> float:
    """Find the last non-zero numeric value in a row (typically the amount column).

    Skips cells that look like row identifiers (single/double digits, letters),
    only considers cells that look like monetary amounts.
    """
    for cell in reversed(row):
        if not cell:
            continue
        cell_str = str(cell).strip()
        # Skip cells that are just row numbers, letters, or status codes
        if re.match(r"^[A-Za-z().\s]{0,5}$", cell_str):
            continue
        if re.match(r"^\d{1,2}\.?$", cell_str):
            continue
        # Skip cells that are clearly labels (more than 10 non-digit chars)
        non_digit_count = sum(1 for c in cell_str if not c.isdigit() and c not in ".,₹ -")
        if non_digit_count > 10:
            continue
        val = _parse_number(cell_str)
        if val != 0.0:
            return val
    return 0.0


def _amount_at_col(row: list, col: int) -> float:
    """Get amount from a specific column index."""
    return _parse_number(_get_cell(row, col))


def _find_amount_col(rows: list[list]) -> int:
    """Determine which column has the amounts by looking at header or data patterns.

    In CBDT Form 16 tables, amounts are typically in columns 2-3 (0-indexed).
    Column 0 = letter/number, Column 1 = description, Column 2+ = amounts.
    """
    # Look for rows with "Rs." in a header cell
    for row in rows[:5]:
        for i, cell in enumerate(row):
            if cell and "Rs." in str(cell):
                return i

    # Default: assume last populated column has the final amount
    # For Part B, it's usually col 2 or 3
    return -1  # Use last non-empty


# ---------------------------------------------------------------------------
# Part B Table Parser
# ---------------------------------------------------------------------------


def parse_form16_tables(tables: list[list[list]]) -> dict | None:
    """Parse Form 16 Part B from extracted table data.

    Args:
        tables: List of tables, each table is a list of rows,
                each row is a list of cell strings.
                These come from pdfplumber.page.extract_tables().

    Returns:
        Structured dict matching Form16x JSON shape, or None if tables
        don't contain recognizable Form 16 Part B data.
    """
    # Flatten all tables into a single row list for Part B
    # (Part B often spans multiple pages/tables)
    all_rows = []
    part_b_started = False
    part_b_ended = False

    for table in tables:
        for row in table:
            row_text = " ".join(str(c) for c in row if c)

            # Detect Part B end (Verification section or Form 12BA)
            if part_b_started and not part_b_ended:
                if ("Verification" in row_text and "certify" not in row_text.lower()) or \
                   "FORM No.12BA" in row_text or "Form 12BA" in row_text or \
                   "Break up for" in row_text:
                    part_b_ended = True

            # Detect Part B start
            if not part_b_started:
                if "PART B" in row_text or "Details of Salary" in row_text:
                    part_b_started = True
                # Also detect if this is the salary table by content
                elif any(c and "section 17(1" in str(c).lower() for c in row):
                    # Only if we haven't ended Part B already (avoid Form 12BA)
                    if not part_b_ended:
                        part_b_started = True

            if part_b_started and not part_b_ended:
                all_rows.append(row)

    if not all_rows:
        log.debug("No Part B tables found in extracted data")
        return None

    log.info("Found %d rows in Part B tables", len(all_rows))

    # --- Extract fields by CBDT row identifiers ---

    # 1. Gross Salary section
    sec_17_1 = 0.0
    sec_17_2 = 0.0
    sec_17_3 = 0.0
    gross_salary_total = 0.0

    for row in all_rows:
        row_text = " ".join(str(c) for c in row if c).lower()
        first = _get_cell(row, 0).lower().strip("(). ")
        second = _get_cell(row, 1).lower()

        # 17(1) - Salary: match truncated text too
        if ("17(1)" in row_text or "17(1" in row_text) and "perquisite" not in row_text and "profit" not in row_text:
            val = _last_nonzero_amount(row)
            if val > 0 and sec_17_1 == 0.0:
                sec_17_1 = val

        # 17(2) - Perquisites
        elif "17(2)" in row_text or ("17(2" in row_text and "perquisite" in row_text):
            val = _last_nonzero_amount(row)
            if val > 0 and sec_17_2 == 0.0:
                sec_17_2 = val

        # 17(3) - Profits in lieu
        elif "17(3)" in row_text or ("17(3" in row_text and "profit" in row_text):
            val = _last_nonzero_amount(row)
            if val > 0 and sec_17_3 == 0.0:
                sec_17_3 = val

    # Total gross salary: find row with (d) Total in the salary section
    for row in all_rows:
        first = _get_cell(row, 0).lower().strip("(). ")
        second = _get_cell(row, 1).lower()
        if first == "d" and "total" in second:
            gross_salary_total = _last_nonzero_amount(row)
            break

    if gross_salary_total == 0.0:
        gross_salary_total = sec_17_1 + sec_17_2 + sec_17_3

    # 2. Section 10 exemptions
    hra = 0.0
    lta = 0.0
    total_exemption = 0.0

    for row in all_rows:
        row_text = " ".join(str(c) for c in row if c).lower()

        if "10(13a)" in row_text or "house rent allowance" in row_text:
            hra = _last_nonzero_amount(row)
        if "10(5)" in row_text or "travel concession" in row_text or "leave travel" in row_text:
            lta = _last_nonzero_amount(row)
        if "total amount of exemption claimed" in row_text:
            total_exemption = _last_nonzero_amount(row)

    if total_exemption == 0.0:
        total_exemption = hra + lta

    # 3. Section 16 deductions
    standard_deduction = 0.0
    entertainment_allowance = 0.0
    professional_tax = 0.0

    for row in all_rows:
        row_text = " ".join(str(c) for c in row if c).lower()

        if "16(ia)" in row_text or "standard deduction" in row_text:
            standard_deduction = _last_nonzero_amount(row)
        if "16(ii)" in row_text and "entertainment" in row_text:
            entertainment_allowance = _last_nonzero_amount(row)
        if "16(iii)" in row_text or ("tax on employment" in row_text and "16" in row_text):
            professional_tax = _last_nonzero_amount(row)

    # 4. Income chargeable under salaries
    income_under_salaries = 0.0
    for row in all_rows:
        row_text = " ".join(str(c) for c in row if c).lower()
        first = _get_cell(row, 0)
        if first.rstrip(".") == "6" or (
            "income chargeable" in row_text and "salaries" in row_text
        ):
            val = _last_nonzero_amount(row)
            if val > 0:
                income_under_salaries = val
                break

    # 5. Gross total income
    gross_total_income = 0.0
    for row in all_rows:
        row_text = " ".join(str(c) for c in row if c).lower()
        first = _get_cell(row, 0)
        if first.rstrip(".") == "9" or "gross total income" in row_text:
            val = _last_nonzero_amount(row)
            if val > 0:
                gross_total_income = val
                break

    # 6. Chapter VI-A deductions
    # In CBDT table format, these are labeled (a) through (n) under row 10
    sec_80c_gross = 0.0
    sec_80c_deductible = 0.0
    sec_80ccc = 0.0
    sec_80ccd_1 = 0.0
    sec_80ccd_1b = 0.0
    sec_80ccd_2 = 0.0
    sec_80d = 0.0
    sec_80e = 0.0
    sec_80ee = 0.0
    sec_80g = 0.0
    sec_80tta = 0.0
    total_vi_a = 0.0

    # Track if we're in Chapter VI-A section
    in_vi_a = False
    vi_a_rows: list[list] = []

    for row in all_rows:
        row_text = " ".join(str(c) for c in row if c).lower()
        first = _get_cell(row, 0)

        # Detect Chapter VI-A section start (row 10)
        if first.rstrip(".") == "10" or "chapter vi-a" in row_text:
            in_vi_a = True
            continue

        # Detect section end (row 11 = aggregate, row 12 = taxable income)
        if first.rstrip(".") in ("11", "12") and in_vi_a:
            # Row 11 = Aggregate of deductible amount
            if first.rstrip(".") == "11" or "aggregate" in row_text:
                # Get amount from cells after the first column
                for cell in row[1:]:
                    if cell:
                        cell_str = str(cell).strip()
                        if re.match(r"^[\d,]+\.?\d*$", cell_str) and len(cell_str) >= 3:
                            val = _parse_number(cell_str)
                            if val > 0:
                                total_vi_a = val
                                break
            in_vi_a = False

        if in_vi_a:
            vi_a_rows.append(row)

    # Parse individual VI-A deductions from collected rows
    for row in vi_a_rows:
        row_text = " ".join(str(c) for c in row if c).lower()
        first = _get_cell(row, 0)
        letter = first.strip("()").lower().rstrip(".")

        # Map letters to deduction sections based on CBDT format
        if "80c" in row_text and "80ccc" not in row_text and "80ccd" not in row_text:
            # Row (a) - Section 80C
            amounts = [_parse_number(c) for c in row[2:] if c]
            if len(amounts) >= 2:
                sec_80c_gross = amounts[0]
                sec_80c_deductible = amounts[1]
            elif len(amounts) == 1:
                sec_80c_gross = amounts[0]
                sec_80c_deductible = amounts[0]

        elif "80ccc" in row_text and "80ccd" not in row_text:
            # Row (b) - Section 80CCC
            sec_80ccc = _last_nonzero_amount(row)

        elif "80ccd" in row_text and "(1)" in row_text and "1b" not in row_text:
            # Row (c) - Section 80CCD(1)
            sec_80ccd_1 = _last_nonzero_amount(row)

        elif "80ccd" in row_text and ("1b" in row_text or "(1b)" in row_text.replace(" ", "")):
            # Row (e) - Section 80CCD(1B)
            sec_80ccd_1b = _last_nonzero_amount(row)

        elif "80ccd" in row_text and "(2)" in row_text:
            # Row (f) - Section 80CCD(2) employer contribution
            # This row has Gross Amount and Deductible Amount columns
            amounts = [_parse_number(c) for c in row[2:] if c]
            non_zero = [a for a in amounts if a > 0]
            sec_80ccd_2 = non_zero[-1] if non_zero else 0.0

        elif "80d" in row_text and "80dd" not in row_text:
            # Row (g) - Section 80D
            sec_80d = _last_nonzero_amount(row)

        elif "80e" in row_text and "80ee" not in row_text:
            # Row (h) - Section 80E
            sec_80e = _last_nonzero_amount(row)

        elif "80ee" in row_text:
            sec_80ee = _last_nonzero_amount(row)

        elif "80g" in row_text:
            # Row (k) - Section 80G
            sec_80g = _last_nonzero_amount(row)

        elif "80tta" in row_text or "80ttb" in row_text:
            # Row (l) - Section 80TTA/80TTB
            sec_80tta = _last_nonzero_amount(row)

        elif "total deduction under section 80c" in row_text:
            # Row (d) - Combined 80C+80CCC+80CCD(1) total
            # Use this if individual 80C wasn't found
            if sec_80c_deductible == 0.0:
                amounts = [_parse_number(c) for c in row[2:] if c]
                if amounts:
                    sec_80c_deductible = amounts[-1]
                    if len(amounts) >= 2:
                        sec_80c_gross = amounts[0]

    # If total wasn't found in row 11, look for it explicitly
    if total_vi_a == 0.0:
        for row in all_rows:
            row_text = " ".join(str(c) for c in row if c).lower()
            if "aggregate" in row_text and "chapter vi" in row_text:
                total_vi_a = _last_nonzero_amount(row)
                break

    # 7. Total taxable income (row 12)
    total_taxable_income = 0.0
    for row in all_rows:
        first = _get_cell(row, 0)
        row_text = " ".join(str(c) for c in row if c).lower()
        if first.rstrip(".") == "12" or "total taxable income" in row_text:
            # Get amount from cells after column 0
            for cell in row[1:]:
                if cell:
                    cell_str = str(cell).strip()
                    if re.match(r"^[\d,]+\.?\d*$", cell_str) and len(cell_str) >= 3:
                        val = _parse_number(cell_str)
                        if val > 0:
                            total_taxable_income = val
                            break
            if total_taxable_income > 0:
                break

    # 8. Tax computation (rows 13-21)
    tax_on_income = 0.0
    rebate_87a = 0.0
    surcharge = 0.0
    cess = 0.0
    relief_89 = 0.0
    net_tax_payable = 0.0

    for row in all_rows:
        first = _get_cell(row, 0)
        row_text = " ".join(str(c) for c in row if c).lower()
        row_num = first.rstrip(".")

        # For tax computation rows, get the amount from numeric cells
        # (skip cells that are labels or row identifiers)
        def _get_tax_amount(r: list) -> float:
            """Get amount from tax computation row, avoiding row number confusion."""
            for cell in r[1:]:  # Skip first column (row number)
                if not cell:
                    continue
                cell_str = str(cell).strip()
                # Must look like a number (digits, commas, dots)
                if re.match(r"^[\d,]+\.?\d*$", cell_str) and len(cell_str) >= 3:
                    val = _parse_number(cell_str)
                    if val > 0:
                        return val
            return 0.0

        if row_num == "13" or ("tax on total income" in row_text and "13" in first):
            val = _get_tax_amount(row)
            if val > 0 and tax_on_income == 0.0:
                tax_on_income = val

        elif row_num == "14" or ("rebate" in row_text and "87a" in row_text):
            rebate_87a = _get_tax_amount(row)

        elif row_num == "15" or "surcharge" in row_text:
            if "16(i" not in row_text:  # Avoid section 16
                val = _get_tax_amount(row)
                if val > 0 and surcharge == 0.0:
                    surcharge = val

        elif row_num == "16" or ("cess" in row_text and "16(i" not in row_text):
            if "health" in row_text or "education" in row_text or "cess" in row_text:
                val = _get_tax_amount(row)
                if val > 0 and cess == 0.0:
                    cess = val

        elif row_num == "18" or ("relief" in row_text and "89" in row_text):
            relief_89 = _get_tax_amount(row)

        elif row_num == "21" or "net tax payable" in row_text:
            val = _get_tax_amount(row)
            if val > 0 and net_tax_payable == 0.0:
                net_tax_payable = val

    # --- Build output dict (same shape as text parser) ---
    result = {
        "form16": {
            "part_a": {
                "employer": {"name": "", "tan": ""},
                "employee": {"name": "", "pan": ""},
                "assessment_year": "",
                "quarterly_tds_summary": {
                    "quarters": [],
                    "total_tds": {"deducted": 0.0, "deposited": 0.0},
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
                    "section_80CCC": {"deductible_amount": sec_80ccc},
                    "section_80CCD_1": {"deductible_amount": sec_80ccd_1},
                    "section_80CCD_1B": {"deductible_amount": sec_80ccd_1b},
                    "section_80CCD_2": {"deductible_amount": sec_80ccd_2},
                    "section_80D": {
                        "medical_insurance_premium_self": sec_80d,
                        "medical_insurance_premium_parents": 0.0,
                        "deductible_amount": sec_80d,
                    },
                    "section_80E": {"deductible_amount": sec_80e},
                    "section_80EE": {"deductible_amount": sec_80ee},
                    "section_80G": {"deductible_amount": sec_80g},
                    "section_80TTA": {"deductible_amount": sec_80tta},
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

    # Validate: check if we got enough data to consider this a successful extraction
    key_fields = [gross_salary_total, total_taxable_income, income_under_salaries]
    fields_found = sum(1 for f in key_fields if f > 0)

    if fields_found < 2:
        log.warning(
            "Table extraction got only %d/3 key fields — insufficient. "
            "Gross=%0.f, Taxable=%.0f, IncomeSalaries=%.0f",
            fields_found, gross_salary_total, total_taxable_income, income_under_salaries,
        )
        return None

    log.info(
        "Table parser extracted: gross_salary=%.0f, taxable=%.0f, "
        "std_deduction=%.0f, 80CCD(2)=%.0f, total_vi_a=%.0f, net_tax=%.0f",
        gross_salary_total, total_taxable_income,
        standard_deduction, sec_80ccd_2, total_vi_a, net_tax_payable,
    )

    return result


# ---------------------------------------------------------------------------
# Part A Table Parser
# ---------------------------------------------------------------------------


def parse_form16_part_a_tables(tables: list[list[list]]) -> dict | None:
    """Parse Form 16 Part A from extracted table data.

    Extracts employer/employee info and quarterly TDS summary from tables.

    Returns:
        Dict with Part A fields, or None if tables don't contain Part A data.
    """
    employer_name = ""
    tan = ""
    employee_name = ""
    pan = ""
    assessment_year = ""
    quarterly_tds: list[dict] = []
    tds_deducted = 0.0
    tds_deposited = 0.0

    tan_re = re.compile(r"\b([A-Z]{4}\d{5}[A-Z])\b")
    pan_re = re.compile(r"\b([A-Z]{5}\d{4}[A-Z])\b")
    ay_re = re.compile(r"(\d{4})\s*[-–]\s*(\d{2,4})")

    for table in tables:
        for row in table:
            row_text = " ".join(str(c) for c in row if c)

            # Look for TAN
            if not tan:
                m = tan_re.search(row_text)
                if m and "TAN" in row_text.upper():
                    tan = m.group(1)

            # Look for PAN (employee)
            if not pan:
                for cell in row:
                    if cell:
                        cell_str = str(cell)
                        m = pan_re.search(cell_str)
                        if m:
                            candidate = m.group(1)
                            # Make sure it's not the TAN (TAN is 4alpha+5digit+1alpha)
                            if len(candidate) == 10 and candidate[3] == "P":
                                # Also verify it's not the same as TAN
                                if not tan or candidate[:4] != tan[:4]:
                                    pan = candidate

            # Look for assessment year
            if not assessment_year:
                m = ay_re.search(row_text)
                if m and ("assessment" in row_text.lower() or "a.y" in row_text.lower()):
                    start = m.group(1)
                    end = m.group(2)
                    if len(end) == 2:
                        assessment_year = f"{start}-{end}"
                    else:
                        assessment_year = f"{start}-{end[2:]}"

            # Look for quarterly TDS data (Q1-Q4 rows with amounts)
            first = _get_cell(row, 0) if row else ""
            q_match = re.match(r"Q([1-4])", first)
            if q_match:
                amounts = [_parse_number(c) for c in row if c and _parse_number(c) > 0]
                if len(amounts) >= 3:
                    quarterly_tds.append({
                        "quarter": f"Q{q_match.group(1)}",
                        "amount_paid": amounts[0],
                        "tds_deducted": amounts[1],
                        "tds_deposited": amounts[2],
                    })
                elif len(amounts) == 2:
                    quarterly_tds.append({
                        "quarter": f"Q{q_match.group(1)}",
                        "amount_paid": 0.0,
                        "tds_deducted": amounts[0],
                        "tds_deposited": amounts[1],
                    })

            # Look for Total (Rs.) row
            if "total" in first.lower() and "rs" in row_text.lower():
                amounts = [_parse_number(c) for c in row if c and _parse_number(c) > 0]
                if len(amounts) >= 3:
                    tds_deducted = amounts[1]
                    tds_deposited = amounts[2]
                elif len(amounts) >= 2:
                    tds_deducted = amounts[-2] if len(amounts) >= 2 else amounts[0]
                    tds_deposited = amounts[-1]

            # Look for employer name
            if not employer_name:
                for cell in row:
                    if cell and isinstance(cell, str):
                        if re.search(
                            r"(PVT|LTD|LIMITED|PRIVATE|CORP|INC|TECHNOLOGIES|SERVICES|DEVELOPMENT|CENTRE|CENTER)",
                            cell, re.IGNORECASE
                        ):
                            # Clean: take first line, strip address
                            name = cell.split("\n")[0].strip()
                            name = re.sub(r"\s*\d{6,}.*$", "", name)
                            if len(name) > 5:
                                employer_name = name
                                break

    if not quarterly_tds and tds_deducted == 0.0:
        return None

    return {
        "employer": {"name": employer_name, "tan": tan},
        "employee": {"name": employee_name, "pan": pan},
        "assessment_year": assessment_year,
        "quarterly_tds": quarterly_tds,
        "total_tds": {"deducted": tds_deducted, "deposited": tds_deposited},
        "extraction_source": "table_parser",
    }


# ---------------------------------------------------------------------------
# Salary Breakup Parser (Form 12BA / Part B Annexure)
# ---------------------------------------------------------------------------


def parse_salary_breakup(tables: list[list[list]], full_text: str = "") -> list[dict]:
    """Parse salary component breakup from Form 16 Annexure / Form 12BA.

    The salary breakup typically appears after Part B in the PDF, under headings
    like "ANNEXURE TO FORM NO. 16" with component-wise salary details
    (Basic, HRA, LTA, Special Allowance, NPS contribution, etc.).

    Uses a dual strategy:
    1. Text-based extraction (primary) — looks for the Annexure section in full PDF text
    2. Table-based extraction (fallback) — scans tables for salary component patterns

    Args:
        tables: All tables extracted from the PDF by pdfplumber.
        full_text: Full text extracted from all PDF pages (preferred for Annexure parsing).

    Returns:
        List of {"component": "ANN_BASIC", "amount": 3579762.0} dicts.
        Empty list if no breakup data found.
    """
    # Strategy 1: Text-based extraction (works for Amazon, most corporate Form 16s)
    if full_text:
        result = _parse_breakup_from_text(full_text)
        if result:
            return result

    # Strategy 2: Table-based extraction (fallback for structured PDFs)
    return _parse_breakup_from_tables(tables)


def _parse_breakup_from_text(full_text: str) -> list[dict]:
    """Extract salary breakup from the Annexure section using text parsing.

    Looks for the section after "ANNEXURE TO FORM NO. 16" or "Salary Details for the period"
    containing component lines like "ANN_BASIC 35,79,762.00".
    """
    # Find annexure section
    annexure_start = -1
    for marker in ("ANNEXURE TO FORM NO. 16", "Salary Details for the period",
                   "Details of Salary Paid and Any Other Exemption"):
        idx = full_text.find(marker)
        if idx >= 0:
            annexure_start = idx
            break

    if annexure_start == -1:
        return []

    annexure_text = full_text[annexure_start:]

    # Find the 17(1) salary section
    sec17_start = -1
    for marker in ("Sec 17(1)", "section 17(1)", "17(1)"):
        idx = annexure_text.find(marker)
        if idx >= 0:
            sec17_start = idx
            break

    if sec17_start == -1:
        return []

    # Extract chunk between 17(1) marker and "Total" or end of section
    chunk = annexure_text[sec17_start:sec17_start + 2000]

    # Pattern: COMPONENT_NAME followed by amount in Indian format (e.g. "35,79,762.00")
    # Handles: "ANN_BASIC 35,79,762.00", "LTA 7,45,785.00", etc.
    pattern = re.compile(
        r'([A-Z][A-Z0-9_]+(?:\s+[A-Z0-9_]+)?)\s+([\d,]+\.\d{2})',
        re.MULTILINE
    )
    matches = pattern.findall(chunk)

    components = []
    for name, amount_str in matches:
        # Skip "Total" row
        if name.upper() == "TOTAL":
            continue
        amount = float(amount_str.replace(',', ''))
        if amount > 0:
            components.append({"component": name.strip(), "amount": amount})

    if components:
        log.info("Salary breakup (text): extracted %d components", len(components))

    return components


def _parse_breakup_from_tables(tables: list[list[list]]) -> list[dict]:
    """Fallback: extract salary breakup from table structure."""
    breakup_rows: list[list] = []
    in_breakup = False
    breakup_ended = False

    for table in tables:
        for row in table:
            row_text = " ".join(str(c) for c in row if c)

            if not in_breakup and not breakup_ended:
                if ("Break up" in row_text or "Salary Break" in row_text or
                    ("Annexure" in row_text and "Part B" in row_text)):
                    in_breakup = True
                    continue
                if "Nature of salary" in row_text or "Nature of Salary" in row_text:
                    in_breakup = True
                    continue

            if in_breakup and not breakup_ended:
                if ("Verification" in row_text or "I hereby certify" in row_text or
                    "Digital Signature" in row_text):
                    breakup_ended = True
                    continue

            if in_breakup and not breakup_ended:
                breakup_rows.append(row)

    if not breakup_rows:
        breakup_rows = _find_breakup_by_content(tables)

    if not breakup_rows:
        log.debug("No salary breakup data found in tables")
        return []

    components: list[dict] = []
    for row in breakup_rows:
        cells = [str(c).strip() if c else "" for c in row]
        joined = " ".join(cells).lower()
        if ("nature" in joined and "amount" in joined) or not any(cells):
            continue

        component_name = ""
        amount = 0.0

        for cell in cells:
            if not cell:
                continue
            val = _parse_number(cell)
            if val > 0 and component_name:
                amount = val
                break
            elif val == 0 and cell and not cell.replace(".", "").replace("-", "").isdigit():
                clean = cell.strip().strip(".")
                if clean and len(clean) > 1 and not clean.isdigit():
                    if clean.lower() not in ("amount", "rs", "inr", "total", "sr", "no", "s.no"):
                        component_name = clean

        if component_name and amount == 0:
            amount = _last_nonzero_amount(row)

        if component_name and amount > 0:
            component_name = re.sub(r"^\d+[\.\)]\s*", "", component_name).strip()
            if component_name:
                components.append({"component": component_name, "amount": amount})

    log.info("Salary breakup (tables): extracted %d components", len(components))
    return components
    """Heuristic: find salary breakup table by content patterns.

    Looks for tables containing typical salary component names like
    Basic, HRA, LTA, Special Allowance, etc.
    """
    salary_keywords = {
        "basic", "hra", "house rent", "lta", "leave travel",
        "special allowance", "conveyance", "transport",
        "dearness", "medical", "nps", "pension",
    }

    best_table = []
    best_score = 0

    for table in tables:
        score = 0
        for row in table:
            row_text = " ".join(str(c) for c in row if c).lower()
            for kw in salary_keywords:
                if kw in row_text:
                    score += 1
                    break

        if score > best_score and score >= 3:
            best_score = score
            best_table = table

    return best_table
