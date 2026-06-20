"""ITR-1 (Sahaj) JSON builder for AY 2026-27.

Generates JSON conforming to the official ITR-1_2026_Main_V1.0 schema
published by the Income Tax Department. This JSON can be uploaded directly
at incometax.gov.in via the offline utility or JSON upload option.

ITR-1 is for resident individuals with:
- Total income ≤ ₹50 lakh (portal enforces max 5125000 on TotalIncome)
- Income from salary/pension, up to 2 house properties, other sources
- LTCG u/s 112A ≤ ₹1.25L (AY 2026-27)
- No business/professional income, no foreign assets

Reference: CBDT Notification — ITR-1 Schema Ver1.0 for AY 2026-27
"""

from __future__ import annotations

from datetime import date

from finagent.models.tax import TaxFiling, TaxRegime


def build_itr1_json(filing: TaxFiling) -> dict:
    """Build ITR-1 JSON from a computed TaxFiling.

    Args:
        filing: A TaxFiling that has been processed by compare_regimes()
                with both regime computations available.

    Returns:
        Dictionary matching the official ITR-1 JSON schema (root: ITR.ITR1).
    """
    regime = filing.recommended_regime or TaxRegime.NEW
    computation = filing.new_regime if regime == TaxRegime.NEW else filing.old_regime

    if computation is None:
        raise ValueError(
            "Tax computation not available. Run /tax/compute first."
        )

    return {
        "ITR": {
            "ITR1": {
                "CreationInfo": _build_creation_info(),
                "Form_ITR1": _build_form_itr1(filing),
                "PersonalInfo": _build_personal_info(filing),
                "FilingStatus": _build_filing_status(filing, regime),
                "ITR1_IncomeDeductions": _build_income_deductions(filing, regime),
                "ITR1_TaxComputation": _build_tax_computation(computation),
                "TaxPaid": _build_tax_paid(filing, computation),
                "Refund": _build_refund(computation),
                "Verification": _build_verification(),
            }
        }
    }


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------


def _build_creation_info() -> dict:
    """CreationInfo — third-party software identification."""
    today = date.today()
    return {
        "SWVersionNo": "1.0",
        "SWCreatedBy": "SW00000000",
        "JSONCreatedBy": "SW00000000",
        "JSONCreationDate": today.strftime("%Y-%m-%d"),
        "IntermediaryCity": "Delhi",
        "Digest": "-",
    }


def _build_form_itr1(filing: TaxFiling) -> dict:
    """Form_ITR1 — form identification header."""
    return {
        "FormName": "ITR-1",
        "Description": "ITR-1 For Individuals having Income from Salary and Other Sources",
        "AssessmentYear": "2026",
        "SchemaVer": "Ver1.0",
        "FormVer": "Ver1.0",
    }


def _build_personal_info(filing: TaxFiling) -> dict:
    """PersonalInfo — assessee identification.

    PAN, Aadhaar, DOB, and address are left as placeholders.
    The user must fill these in the portal after uploading the JSON.
    """
    return {
        "AssesseeName": {
            "FirstName": " ",
            "SurNameOrOrgName": " ",
        },
        "PAN": "AAAAA0000A",
        "Address": {
            "ResidenceNo": " ",
            "LocalityOrArea": " ",
            "CityOrTownOrDistrict": " ",
            "StateCode": "09",
            "CountryCode": "91",
            "CountryCodeMobile": 91,
            "MobileNo": 9999999999,
            "EmailAddress": "placeholder@example.com",
        },
        "SecondaryAdd": "N",
        "DOB": "1990-01-01",
        "EmployerCategory": _employer_category(filing),
    }


def _build_filing_status(filing: TaxFiling, regime: TaxRegime) -> dict:
    """FilingStatus — regime selection, section under which return is filed."""
    return {
        "ReturnFileSec": 11,
        "OptOutNewTaxRegime": "N" if regime == TaxRegime.NEW else "Y",
        "AsseseeRepFlg": "N",
        "ItrFilingDueDate": "2026-07-31",
    }


def _build_income_deductions(filing: TaxFiling, regime: TaxRegime) -> dict:
    """ITR1_IncomeDeductions — the core income and deductions schedule."""
    salary = filing.salary
    other = filing.other_income
    deductions = filing.deductions

    # --- Gross Salary ---
    gross_salary_total = salary.gross_salary + salary.perquisites + salary.profits_in_lieu

    # --- Allowances exempt u/s 10 ---
    exemptions_10 = salary.hra_exemption + salary.lta_exemption + salary.other_exemptions
    if regime == TaxRegime.NEW:
        exemptions_10 = 0

    # Net salary = Gross - Exemptions u/s 10
    net_salary = max(0, gross_salary_total - exemptions_10)

    # --- Section 16 deductions ---
    if regime == TaxRegime.NEW:
        std_deduction = min(salary.standard_deduction if salary.standard_deduction > 0 else 75000, 75000)
        entertainment_alw = 0
        professional_tax = 0
    else:
        std_deduction = min(salary.standard_deduction if salary.standard_deduction > 0 else 50000, 75000)
        entertainment_alw = min(int(salary.entertainment_allowance), 5000)
        professional_tax = min(int(salary.professional_tax), 5000)

    deduction_us16 = std_deduction + entertainment_alw + professional_tax

    # Income from salary = Net salary - Section 16
    income_from_sal = max(0, net_salary - deduction_us16)

    # --- House Property ---
    # Build property details if rental income exists
    property_details = []
    total_hp_income = 0

    if other.rental_income > 0 or deductions.home_loan_interest > 0:
        net_rental = other.rental_income - other.rental_municipal_tax
        if regime == TaxRegime.NEW:
            hp_std_deduction = 0
        else:
            hp_std_deduction = int(0.30 * max(0, net_rental))
        hp_interest = min(int(deductions.home_loan_interest), 200000) if regime == TaxRegime.OLD else 0
        total_hp_income = int(net_rental) - hp_std_deduction - hp_interest
    elif deductions.home_loan_interest > 0 and regime == TaxRegime.OLD:
        # Self-occupied property with no rental income but home loan interest
        hp_interest = min(int(deductions.home_loan_interest), 200000)
        total_hp_income = -hp_interest

    # --- Income from Other Sources ---
    other_src_items = []
    if other.savings_interest > 0:
        other_src_items.append({"OthSrcNatureDesc": "SAV", "OthSrcOthAmount": int(other.savings_interest)})
    if other.fd_interest > 0:
        other_src_items.append({"OthSrcNatureDesc": "IFD", "OthSrcOthAmount": int(other.fd_interest)})
    if other.rd_interest > 0:
        other_src_items.append({"OthSrcNatureDesc": "IFD", "OthSrcOthAmount": int(other.rd_interest)})
    if other.dividend_income > 0:
        other_src_items.append({"OthSrcNatureDesc": "DIV", "OthSrcOthAmount": int(other.dividend_income)})
    if other.other_sources > 0:
        other_src_items.append({"OthSrcNatureDesc": "OTH", "OthSrcOthAmount": int(other.other_sources)})

    income_oth_src = int(
        other.savings_interest + other.fd_interest + other.rd_interest
        + other.dividend_income + other.other_sources
    )

    # Deduction u/s 57(iia) — family pension (not applicable for most salaried)
    deduction_us57iia = 0

    # --- Gross Total Income ---
    gross_tot_income = income_from_sal + max(0, total_hp_income) + income_oth_src

    # For LTCG 112A (AY 2026-27 allows up to 1.25L in ITR-1)
    ltcg_112a = min(int(filing.capital_gains.equity_ltcg), 125000) if filing.capital_gains.equity_ltcg > 0 else 0
    gross_tot_income_inc_ltcg = gross_tot_income + ltcg_112a

    # --- Chapter VI-A Deductions ---
    usr_deductions = _compute_usr_deductions(filing, regime)
    elig_deductions = _compute_eligible_deductions(filing, regime)
    total_chapter_via = elig_deductions["TotalChapVIADeductions"]

    # --- Total Income ---
    total_income = max(0, gross_tot_income_inc_ltcg - total_chapter_via)
    # Portal caps TotalIncome at 5125000 for ITR-1
    total_income = min(total_income, 5125000)

    result = {
        "GrossSalary": int(gross_salary_total),
        "Salary": int(salary.gross_salary),
        "PerquisitesValue": int(salary.perquisites),
        "ProfitsInSalary": int(salary.profits_in_lieu),
        "AllwncExemptUs10": {
            "TotalAllwncExemptUs10": int(exemptions_10),
        },
        "NetSalary": int(net_salary),
        "DeductionUs16": int(deduction_us16),
        "DeductionUs16ia": int(std_deduction),
        "EntertainmentAlw16ii": entertainment_alw,
        "ProfessionalTaxUs16iii": professional_tax,
        "IncomeFromSal": int(income_from_sal),
        "TotalIncomeChargeableUnHP": int(total_hp_income),
        "IncomeOthSrc": int(income_oth_src),
        "OthersInc": {
            "OthersIncDtlsOthSrc": other_src_items,
        },
        "DeductionUs57iia": deduction_us57iia,
        "GrossTotIncome": int(gross_tot_income),
        "GrossTotIncomeIncLTCG112A": int(gross_tot_income_inc_ltcg),
        "UsrDeductUndChapVIA": usr_deductions,
        "DeductUndChapVIA": elig_deductions,
        "TotalIncome": int(total_income),
    }

    # Add AllwncExemptUs10Dtls if there are exemptions
    if exemptions_10 > 0 and regime == TaxRegime.OLD:
        exempt_dtls = []
        if salary.hra_exemption > 0:
            exempt_dtls.append({"SalNatureDesc": "10(13A)", "SalOthAmount": int(salary.hra_exemption)})
        if salary.lta_exemption > 0:
            exempt_dtls.append({"SalNatureDesc": "10(5)", "SalOthAmount": int(salary.lta_exemption)})
        if salary.other_exemptions > 0:
            exempt_dtls.append({"SalNatureDesc": "10(14)(i)", "SalOthAmount": int(salary.other_exemptions)})
        if exempt_dtls:
            result["AllwncExemptUs10"]["AllwncExemptUs10Dtls"] = exempt_dtls

    # Add ExemptIncAgriOthUs10 (required: total = 0 if none)
    result["ExemptIncAgriOthUs10"] = {
        "ExemptIncAgriOthUs10Total": 0,
    }

    return result


def _build_tax_computation(computation) -> dict:
    """ITR1_TaxComputation — tax payable, rebate, cess, interest."""
    tax_on_income = int(computation.tax_on_income)
    rebate = int(computation.rebate_87a)
    tax_after_rebate = max(0, tax_on_income - rebate)
    surcharge = int(computation.surcharge)
    cess = int(computation.cess)
    gross_tax_liability = tax_after_rebate + surcharge + cess
    section_89 = 0
    net_tax_liability = max(0, gross_tax_liability - section_89)

    return {
        "TotalTaxPayable": tax_on_income,
        "Rebate87A": rebate,
        "TaxPayableOnRebate": tax_after_rebate,
        "EducationCess": cess,
        "GrossTaxLiability": gross_tax_liability,
        "Section89": section_89,
        "NetTaxLiability": net_tax_liability,
        "TotalIntrstPay": 0,
        "IntrstPay": {
            "IntrstPayUs234A": 0,
            "IntrstPayUs234B": 0,
            "IntrstPayUs234C": 0,
            "LateFilingFee234F": 0,
        },
        "TotTaxPlusIntrstPay": net_tax_liability,
    }


def _build_tax_paid(filing: TaxFiling, computation) -> dict:
    """TaxPaid — TDS, advance tax, self-assessment tax."""
    tds_salary = int(filing.salary.tds_deducted)
    advance_tax = int(filing.advance_tax_paid)
    self_assessment = int(filing.self_assessment_tax_paid)
    total_taxes_paid = tds_salary + advance_tax + self_assessment

    # Balance tax payable = Net tax liability - total taxes paid
    net_tax = int(computation.total_tax_liability)
    bal_tax_payable = max(0, net_tax - total_taxes_paid)

    return {
        "TaxesPaid": {
            "AdvanceTax": advance_tax,
            "TDS": tds_salary,
            "TCS": 0,
            "SelfAssessmentTax": self_assessment,
            "TotalTaxesPaid": total_taxes_paid,
        },
        "BalTaxPayable": bal_tax_payable,
    }


def _build_refund(computation) -> dict:
    """Refund — refund due if taxes paid exceed liability."""
    refund_or_payable = computation.tax_refund_or_payable
    refund_due = int(abs(refund_or_payable)) if refund_or_payable < 0 else 0

    return {
        "RefundDue": refund_due,
        "BankAccountDtls": {
            "AddtnlBankDetails": [
                {
                    "IFSCCode": "SBIN0000001",
                    "BankName": "State Bank of India",
                    "BankAccountNo": "00000000001",
                    "AccountType": "SB",
                    "UseForRefund": "true",
                }
            ]
        },
    }


def _build_verification() -> dict:
    """Verification — declaration details (placeholders for user to fill)."""
    return {
        "Declaration": {
            "AssesseeVerName": " ",
            "FatherName": " ",
            "AssesseeVerPAN": "AAAAA0000A",
        },
        "Capacity": "S",
        "Place": " ",
    }


# ---------------------------------------------------------------------------
# Deduction helpers
# ---------------------------------------------------------------------------


def _compute_usr_deductions(filing: TaxFiling, regime: TaxRegime) -> dict:
    """UsrDeductUndChapVIA — user-claimed deduction amounts (before cap validation).

    This is the 'as-entered' values. The portal validates caps separately.
    """
    deductions = filing.deductions

    if regime == TaxRegime.NEW:
        # New regime: only 80CCD employer NPS allowed
        return {
            "Section80C": 0,
            "Section80CCC": 0,
            "Section80CCDEmployeeOrSE": 0,
            "Section80CCD1B": 0,
            "Section80CCDEmployer": int(deductions.employer_nps_80ccd2),
            "Section80D": 0,
            "Section80DD": 0,
            "Section80DDB": 0,
            "Section80E": 0,
            "Section80EE": 0,
            "Section80EEA": 0,
            "Section80EEB": 0,
            "Section80G": 0,
            "Section80GG": 0,
            "Section80GGA": 0,
            "Section80GGC": 0,
            "Section80U": 0,
            "Section80TTA": 0,
            "Section80TTB": 0,
            "AnyOthSec80CCH": 0,
            "TotalChapVIADeductions": int(deductions.employer_nps_80ccd2),
        }

    # Old regime — full deductions
    sec_80c = int(deductions.sec_80c_total)
    sec_80ccd_1b = int(min(deductions.nps_additional, 50000))
    sec_80ccd_employer = int(deductions.employer_nps_80ccd2)
    sec_80d = int(deductions.self_premium + deductions.parents_premium + deductions.preventive_health)
    sec_80e = int(deductions.education_loan_interest)
    sec_80g = int(deductions.donations_100_pct + deductions.donations_50_pct)
    sec_80tta = int(deductions.savings_interest_deduction)

    total = sec_80c + sec_80ccd_1b + sec_80ccd_employer + sec_80d + sec_80e + sec_80g + sec_80tta

    return {
        "Section80C": sec_80c,
        "Section80CCC": 0,
        "Section80CCDEmployeeOrSE": 0,
        "Section80CCD1B": sec_80ccd_1b,
        "Section80CCDEmployer": sec_80ccd_employer,
        "Section80D": sec_80d,
        "Section80DD": 0,
        "Section80DDB": 0,
        "Section80E": sec_80e,
        "Section80EE": 0,
        "Section80EEA": 0,
        "Section80EEB": 0,
        "Section80G": sec_80g,
        "Section80GG": 0,
        "Section80GGA": 0,
        "Section80GGC": 0,
        "Section80U": 0,
        "Section80TTA": sec_80tta,
        "Section80TTB": 0,
        "AnyOthSec80CCH": 0,
        "TotalChapVIADeductions": total,
    }


def _compute_eligible_deductions(filing: TaxFiling, regime: TaxRegime) -> dict:
    """DeductUndChapVIA — eligible deduction amounts (after applying caps).

    This applies the statutory caps per section.
    """
    deductions = filing.deductions

    if regime == TaxRegime.NEW:
        employer_nps = int(deductions.employer_nps_80ccd2)
        return {
            "Section80C": 0,
            "Section80CCC": 0,
            "Section80CCDEmployeeOrSE": 0,
            "Section80CCD1B": 0,
            "Section80CCDEmployer": employer_nps,
            "Section80D": 0,
            "Section80DD": 0,
            "Section80DDB": 0,
            "Section80E": 0,
            "Section80EE": 0,
            "Section80EEA": 0,
            "Section80EEB": 0,
            "Section80G": 0,
            "Section80GG": 0,
            "Section80GGA": 0,
            "Section80GGC": 0,
            "Section80U": 0,
            "Section80TTA": 0,
            "Section80TTB": 0,
            "AnyOthSec80CCH": 0,
            "TotalChapVIADeductions": employer_nps,
        }

    # Old regime — apply statutory caps
    sec_80c = min(int(deductions.sec_80c_total), 150000)
    sec_80ccd_1b = min(int(deductions.nps_additional), 50000)
    sec_80ccd_employer = int(deductions.employer_nps_80ccd2)
    sec_80d = min(int(deductions.self_premium + deductions.parents_premium + deductions.preventive_health), 100000)
    sec_80e = int(deductions.education_loan_interest)  # No cap
    sec_80g_amount = int(deductions.donations_100_pct + (deductions.donations_50_pct * 0.50))
    sec_80tta = min(int(deductions.savings_interest_deduction), 10000)

    total = sec_80c + sec_80ccd_1b + sec_80ccd_employer + sec_80d + sec_80e + sec_80g_amount + sec_80tta

    return {
        "Section80C": sec_80c,
        "Section80CCC": 0,
        "Section80CCDEmployeeOrSE": 0,
        "Section80CCD1B": sec_80ccd_1b,
        "Section80CCDEmployer": sec_80ccd_employer,
        "Section80D": sec_80d,
        "Section80DD": 0,
        "Section80DDB": 0,
        "Section80E": sec_80e,
        "Section80EE": 0,
        "Section80EEA": 0,
        "Section80EEB": 0,
        "Section80G": sec_80g_amount,
        "Section80GG": 0,
        "Section80GGA": 0,
        "Section80GGC": 0,
        "Section80U": 0,
        "Section80TTA": sec_80tta,
        "Section80TTB": 0,
        "AnyOthSec80CCH": 0,
        "TotalChapVIADeductions": total,
    }


# ---------------------------------------------------------------------------
# Utility helpers
# ---------------------------------------------------------------------------


def _employer_category(filing: TaxFiling) -> str:
    """Determine employer category code per schema enum.

    CGOV/SGOV/PSU/PE/PESG/PEPS/PEO/OTH/NA
    """
    employer = filing.salary.employer_name.lower()
    if any(kw in employer for kw in ["central government", "central govt"]):
        return "CGOV"
    if any(kw in employer for kw in ["state government", "state govt"]):
        return "SGOV"
    if any(kw in employer for kw in ["psu", "public sector"]):
        return "PSU"
    if employer:
        return "OTH"
    return "NA"
