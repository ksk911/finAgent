"""ITR-2 JSON builder for AY 2026-27.

Generates JSON conforming to the official ITR-2_2026_Main_V1.0 schema
published by the Income Tax Department. This JSON can be uploaded directly
at incometax.gov.in via the offline utility or JSON upload option.

ITR-2 is required when the taxpayer has:
- Capital gains (equity, debt, property, gold, RSU)
- F&O / derivatives (non-speculative business income)
- Freelance / professional income (44ADA)
- Crypto / VDA income
- Multiple house properties
- Salary > ₹50L
- Foreign assets or income

Schedules covered:
- PartA_GEN1: Personal info + filing status
- ScheduleS: Salary income
- ScheduleHP: House property (multiple properties)
- ScheduleCGFor23: Capital gains (all asset classes)
- Schedule112A: Per-ISIN equity LTCG transactions
- ScheduleOS: Other sources (interest, dividends, etc.)
- ScheduleBP: Business/professional income (F&O, 44ADA)
- ScheduleVDA: Virtual Digital Assets (crypto)
- ScheduleVIA: Chapter VI-A deductions
- PartB_TI: Total income computation
- PartB_TTI: Tax computation + liability
- ScheduleTDS: TDS details (salary + non-salary)
- ScheduleIT: Advance tax / self-assessment payments
- Verification: Declaration

Reference: CBDT Notification — ITR-2 Schema Ver1.0 for AY 2026-27
"""

from __future__ import annotations

from datetime import date

from finagent.models.tax import (
    HousePropertyEntry,
    TaxComputation,
    TaxFiling,
    TaxRegime,
)


def build_itr2_json(filing: TaxFiling) -> dict:
    """Build ITR-2 JSON from a computed TaxFiling.

    PRECONDITION: This function must only be called after the filing passes
    validate_filing() from finagent.tax.validate. The service layer
    (generate_itr) enforces this gate. Calling this directly with incomplete
    personal info will produce invalid output — the validator catches missing
    PAN, Aadhaar, name, DOB, address, and bank details before we get here.

    Args:
        filing: A TaxFiling that has been processed by compare_regimes()
                with both regime computations available, and has passed
                validate_filing() without errors.

    Returns:
        Dictionary matching the official ITR-2 JSON schema (root: ITR.ITR2).

    Raises:
        ValueError: If tax computation has not been run.
    """
    regime = filing.recommended_regime or TaxRegime.NEW
    computation = filing.new_regime if regime == TaxRegime.NEW else filing.old_regime

    if computation is None:
        raise ValueError(
            "Tax computation not available. Run /tax/compute first."
        )

    itr2 = {
        "CreationInfo": _build_creation_info(),
        "Form_ITR2": _build_form_itr2(filing),
        "PartA_GEN1": _build_part_a_gen1(filing, regime),
        "ScheduleS": _build_schedule_s(filing, regime),
        "ScheduleCGFor23": _build_schedule_cg(filing, regime),
        "Schedule112A": _build_schedule_112a(filing),
        "ScheduleOS": _build_schedule_os(filing),
        "ScheduleVIA": _build_schedule_via(filing, regime),
        "ScheduleCYLA": _build_schedule_cyla(filing, computation),
        "ScheduleBFLA": _build_schedule_bfla(filing, computation),
        "ScheduleSI": _build_schedule_si(filing, computation),
        "PartB-TI": _build_part_b_ti(filing, computation, regime),
        "PartB_TTI": _build_part_b_tti(filing, computation),
        "ScheduleTDS1": _build_schedule_tds1(filing),
        "ScheduleTDS2": _build_schedule_tds2(filing),
        "ScheduleIT": _build_schedule_it(filing),
        "Verification": _build_verification(filing),
    }

    # Optional schedules — only include when there is relevant data
    if filing.house_property.properties:
        itr2["ScheduleHP"] = _build_schedule_hp(filing)

    if (filing.capital_gains.fno_profit != 0
            or filing.capital_gains.fno_turnover > 0
            or filing.freelance_income.gross_receipts > 0):
        # Note: ScheduleBP is NOT part of ITR-2 schema. If user has business income,
        # they need ITR-3. F&O profit is reported within ScheduleCGFor23 for ITR-2.
        # We intentionally do NOT include ScheduleBP.
        pass

    if filing.crypto_income.sale_value > 0:
        itr2["ScheduleVDA"] = _build_schedule_vda(filing)

    if filing.foreign_assets.has_any_assets:
        itr2["ScheduleFA"] = _build_schedule_fa(filing)
        itr2["ScheduleTR1"] = _build_schedule_tr(filing)
    fsi = _build_schedule_fsi(filing)
    if fsi is not None:
        itr2["ScheduleFSI"] = fsi

    return {"ITR": {"ITR2": itr2}}


# ===========================================================================
# CreationInfo + Form Header
# ===========================================================================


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


def _build_form_itr2(filing: TaxFiling) -> dict:
    """Form_ITR2 — form identification header."""
    # Extract AY start year from assessment_year (e.g. "2026-27" → "2026")
    ay = filing.assessment_year.split("-")[0] if filing.assessment_year else "2026"
    return {
        "FormName": "ITR-2",
        "Description": "For Individuals and HUFs not having income from profits and gains of business or profession",
        "AssessmentYear": ay,
        "SchemaVer": "Ver1.0",
        "FormVer": "Ver1.0",
    }


# ===========================================================================
# PartA_GEN1 — Personal Information + Filing Status
# ===========================================================================


def _build_part_a_gen1(filing: TaxFiling, regime: TaxRegime) -> dict:
    """PartA_GEN1 — personal details and filing status."""
    pi = filing.personal_info

    # Use explicit name fields; fall back to splitting full name if not provided
    if pi.first_name or pi.last_name:
        first_name = pi.first_name or " "
        middle_name = pi.middle_name or ""
        last_name = pi.last_name or " "
    else:
        name_parts = pi.name.strip().split() if pi.name.strip() else [" "]
        first_name = name_parts[0] if name_parts else " "
        middle_name = name_parts[1] if len(name_parts) > 2 else ""
        last_name = name_parts[-1] if len(name_parts) > 1 else " "

    return {
        "PersonalInfo": {
            "AssesseeName": {
                "FirstName": first_name,
                "MiddleName": middle_name,
                "SurNameOrOrgName": last_name,
            },
            "PAN": pi.pan or "AAAAA0000A",
            "AadhaarCardNo": pi.aadhaar or "000000000000",
            "DOB": pi.dob or "1990-01-01",
            "Address": {
                "ResidenceNo": pi.address or " ",
                "LocalityOrArea": pi.city or " ",
                "CityOrTownOrDistrict": pi.city or " ",
                "StateCode": _state_code(pi.state),
                "PinCode": int(pi.pin_code) if pi.pin_code else 110001,
                "CountryCode": "91",
                "CountryCodeMobile": 91,
                "MobileNo": int(pi.mobile) if pi.mobile and pi.mobile.isdigit() else 9999999999,
                "EmailAddress": pi.email or "placeholder@example.com",
            },
            "SecondaryAdd": "N",
            "Status": "I",  # Individual
        },
        "FilingStatus": {
            "ReturnFileSec": 11,  # Section 139(1) — on or before due date
            "OptOutNewTaxRegime": "N" if regime == TaxRegime.NEW else "Y",
            "SeventhProvisio139": "N",
            "HeldUnlistedEqShrPrYrFlg": "N",
            "FiiFpiFlag": "N",
            "ResidentialStatus": "RES",  # Resident
            "ItrFilingDueDate": "2026-07-31",
        },
    }


# ===========================================================================
# ScheduleS — Salary Income
# ===========================================================================


def _build_schedule_s(filing: TaxFiling, regime: TaxRegime) -> dict:
    """ScheduleS — detailed salary income computation."""
    salary = filing.salary

    gross_salary = int(salary.gross_salary + salary.perquisites + salary.profits_in_lieu)

    # Section 10 exemptions
    if regime == TaxRegime.NEW:
        exemptions = 0
    else:
        exemptions = int(salary.hra_exemption + salary.lta_exemption + salary.other_exemptions)

    net_salary = max(0, gross_salary - exemptions)

    # Section 16 deductions
    if regime == TaxRegime.NEW:
        std_deduction = 75000
        professional_tax = 0
        entertainment = 0
    else:
        std_deduction = int(salary.standard_deduction) if salary.standard_deduction > 0 else 50000
        professional_tax = int(salary.professional_tax)
        entertainment = int(salary.entertainment_allowance)

    deduction_us16 = std_deduction + professional_tax + entertainment
    income_from_salary = max(0, net_salary - deduction_us16)

    result = {
        "Salaries": [
            {
                "NameOfEmployer": salary.employer_name or "Employer",
                "NatureOfEmployment": "OTH",
                "TANofEmployer": salary.employer_tan or "AAAA00000A",
                "AddressDetail": {
                    "AddrDetail": salary.employer_address or salary.employer_name or "Employer",
                    "CityOrTownOrDistrict": salary.employer_city or _employer_city_from_tan(salary.employer_tan),
                    "StateCode": _state_code(salary.employer_state) if salary.employer_state else _state_from_tan(salary.employer_tan),
                    "PinCode": int(salary.employer_pin_code) if salary.employer_pin_code else 110001,
                },
                "Salarys": {
                    "GrossSalary": gross_salary,
                    "Salary": int(salary.gross_salary),
                    "NatureOfSalary": _build_nature_of_salary(salary),
                    "ValueOfPerquisites": int(salary.perquisites),
                    "NatureOfPerquisites": _build_nature_of_perquisites(salary),
                    "ProfitsinLieuOfSalary": int(salary.profits_in_lieu),
                    "IncomeNotified89A": 0,
                    "IncomeNotifiedOther89A": 0,
                },
            }
        ],
        "TotalGrossSalary": gross_salary,
        "AllwncExtentExemptUs10": exemptions,
        "NetSalary": net_salary,
        "DeductionUS16": deduction_us16,
        "DeductionUnderSection16ia": std_deduction,
        "EntertainmntalwncUs16ii": entertainment,
        "ProfessionalTaxUs16iii": professional_tax,
        "TotIncUnderHeadSalaries": income_from_salary,
    }

    # Add exemption details
    if exemptions > 0 and regime == TaxRegime.OLD:
        exempt_dtls = []
        if salary.hra_exemption > 0:
            exempt_dtls.append({"SalNatureDesc": "10(13A)", "SalOthAmount": int(salary.hra_exemption)})
        if salary.lta_exemption > 0:
            exempt_dtls.append({"SalNatureDesc": "10(5)", "SalOthAmount": int(salary.lta_exemption)})
        if salary.other_exemptions > 0:
            exempt_dtls.append({"SalNatureDesc": "10(14)(i)", "SalOthAmount": int(salary.other_exemptions)})
        if exempt_dtls:
            result["AllwncExemptUs10"] = {"AllwncExemptUs10Dtls": exempt_dtls}

    return result


# ===========================================================================
# ScheduleHP — House Property Income
# ===========================================================================


def _build_schedule_hp(filing: TaxFiling) -> dict:
    """ScheduleHP — income from house property (multiple properties)."""
    properties = filing.house_property.properties
    if not properties:
        return {
            "PropertyDetails": [],
            "TotalIncomeChargeableUnHP": 0,
        }

    prop_details = []
    total_hp_income = 0

    for i, prop in enumerate(properties, 1):
        hp_entry = _build_hp_entry(prop, i)
        prop_details.append(hp_entry)
        total_hp_income += hp_entry["IncomeOfHP"]

    return {
        "PropertyDetails": prop_details,
        "TotalIncomeChargeableUnHP": int(total_hp_income),
    }


def _build_hp_entry(prop: HousePropertyEntry, index: int) -> dict:
    """Build a single property entry for ScheduleHP."""
    if prop.property_type == "self_occupied":
        # Self-occupied: Annual value = 0, loss from interest (capped at ₹2L)
        total_interest = prop.loan_interest + (prop.pre_construction_interest / 5)
        interest_capped = min(total_interest, 200000)
        income = -int(interest_capped)

        return {
            "PropertyNo": index,
            "IfLetOut": "S",  # S = Self-Occupied
            "Address": prop.address or " ",
            "CoOwner": prop.coowner or "",
            "CoOwnerPAN": prop.coowner_pan or "",
            "OwnershipPercentage": int(prop.ownership_pct),
            "AnnualLetableValue": 0,
            "MunicipalTax": 0,
            "NetAnnualValue": 0,
            "StandardDeduction30Pct": 0,
            "InterestPayable": int(interest_capped),
            "PreConstructionInterest": int(prop.pre_construction_interest / 5) if prop.pre_construction_interest > 0 else 0,
            "IncomeOfHP": income,
            "LenderName": prop.lender_name or "",
            "LenderPAN": prop.lender_pan or "",
        }
    else:
        # Let-out: NAV = Rent - Municipal Tax, 30% standard deduction
        nav = max(0, prop.annual_rent - prop.municipal_tax)
        std_deduction_30 = int(nav * 0.30)
        total_interest = prop.loan_interest + (prop.pre_construction_interest / 5)
        income = int(nav - std_deduction_30 - total_interest)

        return {
            "PropertyNo": index,
            "IfLetOut": "L",  # L = Let-Out
            "Address": prop.address or " ",
            "TenantName": prop.tenant or "",
            "TenantPAN": prop.tenant_pan or "",
            "OwnershipPercentage": int(prop.ownership_pct),
            "AnnualLetableValue": int(prop.annual_rent),
            "MunicipalTax": int(prop.municipal_tax),
            "NetAnnualValue": int(nav),
            "StandardDeduction30Pct": std_deduction_30,
            "InterestPayable": int(total_interest),
            "PreConstructionInterest": int(prop.pre_construction_interest / 5) if prop.pre_construction_interest > 0 else 0,
            "IncomeOfHP": income,
            "LenderName": prop.lender_name or "",
            "LenderPAN": prop.lender_pan or "",
        }


# ===========================================================================
# ScheduleCGFor23 — Capital Gains
# ===========================================================================


def _build_schedule_cg(filing: TaxFiling, regime: TaxRegime) -> dict:
    """ScheduleCGFor23 — capital gains by asset class and holding period."""
    cg = filing.capital_gains

    # --- Short-term capital gains ---
    # Section 111A (equity STCG @ 20%)
    equity_stcg = int(cg.equity_stcg + cg.mf_stcg)
    # RSU STCG
    rsu_gain = max(0, cg.rsu_sale - cg.rsu_cost)
    if not cg.rsu_is_ltcg and rsu_gain > 0:
        equity_stcg += int(rsu_gain)

    # STCG at slab rate (debt, property STCG, gold STCG)
    stcg_slab = int(cg.debt_stcg + cg.debt_ltcg + cg.property_stcg)
    # Gold STCG (if held < 2 years)
    gold_gain = max(0, cg.gold_sale - cg.gold_cost)
    gold_is_stcg = _is_gold_stcg(cg.gold_year)
    if gold_is_stcg and gold_gain > 0:
        stcg_slab += int(gold_gain)

    total_stcg = equity_stcg + stcg_slab

    # --- Long-term capital gains ---
    # Section 112A (equity LTCG @ 12.5%, exempt up to ₹1.25L)
    equity_ltcg_total = int(cg.equity_ltcg + cg.mf_ltcg)
    # RSU LTCG
    if cg.rsu_is_ltcg and rsu_gain > 0:
        equity_ltcg_total += int(rsu_gain)
    equity_ltcg_exempt = min(equity_ltcg_total, 125000)
    equity_ltcg_taxable = max(0, equity_ltcg_total - 125000)

    # Section 112 (property LTCG, gold LTCG @ 12.5%)
    property_ltcg = int(cg.property_ltcg)
    gold_ltcg = 0
    if not gold_is_stcg and gold_gain > 0:
        gold_ltcg = int(gold_gain)

    ltcg_112 = property_ltcg + gold_ltcg
    total_ltcg = equity_ltcg_taxable + ltcg_112

    return {
        "ShortTermCapGainFor23": {
            "NRITransacSec48Dtl": {
                "NRItaxSTTPaid": 0,
                "NRItaxSTTNotPaid": 0,
            },
            "NRISecur115AD": {
                "FullValueConsdRecvUnqshr": 0,
                "FairMrktValueUnqshr": 0,
                "FullValueConsdSec50CA": 0,
                "FullValueConsdOthUnqshr": 0,
                "FullConsideration": 0,
                "DeductSec48": {"AquisitCost": 0, "ImproveCost": 0, "ExpOnTrans": 0, "TotalDedn": 0},
                "BalanceCG": 0,
                "LossSec94of7Or94of8": 0,
                "CapgainonAssets": 0,
            },
            "SaleOnOtherAssets": {
                "FullValueConsdRecvUnqshr": 0,
                "FairMrktValueUnqshr": 0,
                "FullValueConsdSec50CA": 0,
                "FullValueConsdOthUnqshr": 0,
                "FullConsideration": 0,
                "DeductSec48": {"AquisitCost": 0, "ImproveCost": 0, "ExpOnTrans": 0, "TotalDedn": 0},
                "BalanceCG": 0,
                "LossSec94of7Or94of8": 0,
                "CapgainonAssets": 0,
            },
            "TotalAmtDeemedStcg": 0,
            "PassThrIncNatureSTCG": 0,
            "TotalAmtNotTaxUsDTAAStcg": 0,
            "TotalAmtTaxUsDTAAStcg": 0,
            "TotalSTCG": total_stcg,
        },
        "LongTermCapGain23": {
            "SaleOfEquityShareUs112A": {
                "BalanceCG": equity_ltcg_taxable,
                "DeductionUs54F": 0,
                "CapgainonAssets": equity_ltcg_taxable,
            },
            "NRISaleOfEquityShareUs112A": {
                "BalanceCG": 0,
                "DeductionUs54F": 0,
                "CapgainonAssets": 0,
            },
            "NRISaleofForeignAsset": {
                "SaleonSpecAsset": 0,
                "DednSpecAssetus115": 0,
                "BalonSpeciAsset": 0,
            },
            "SaleofAssetNADtls": {
                "SaleofAssetNA": {
                    "FullValueConsdRecvUnqshr": 0,
                    "FairMrktValueUnqshr": 0,
                    "FullValueConsdSec50CA": 0,
                    "FullValueConsdOthUnqshr": 0,
                    "FullConsideration": 0,
                    "DeductSec48": {"AquisitCost": 0, "ImproveCost": 0, "ExpOnTrans": 0, "TotalDedn": 0},
                    "BalanceCG": 0,
                    "DeductionUs54F": 0,
                    "CapgainonAssets": 0,
                },
            },
            "TotalAmtDeemedLtcg": 0,
            "PassThrIncNatureLTCG": 0,
            "TotalAmtNotTaxUsDTAALtcg": 0,
            "TotalAmtTaxUsDTAALtcg": 0,
            "TotalLTCG": total_ltcg,
        },
        "SumOfCGIncm": total_stcg + total_ltcg,
        "IncmFromVDATrnsf": int(filing.crypto_income.taxable_gain) if hasattr(filing, 'crypto_income') else 0,
        "TotScheduleCGFor23": total_stcg + total_ltcg + (int(filing.crypto_income.taxable_gain) if hasattr(filing, 'crypto_income') else 0),
        "CurrYrLosses": _build_curr_yr_losses(),
        "AccruOrRecOfCG": _build_accru_or_rec_of_cg(),
    }


def _build_curr_yr_losses() -> dict:
    """CurrYrLosses — inter-head set-off of current year CG losses (all zeroes for simple filings)."""
    zero_stcg = {"CurrYearIncome": 0, "StclSetoff30Per": 0, "StclSetoffAppRate": 0, "StclSetoffDTAARate": 0, "CurrYrCapGain": 0}
    zero_stcg_30 = {"CurrYearIncome": 0, "StclSetoff20Per": 0, "StclSetoffAppRate": 0, "StclSetoffDTAARate": 0, "CurrYrCapGain": 0}
    zero_stcg_app = {"CurrYearIncome": 0, "StclSetoff20Per": 0, "StclSetoff30Per": 0, "StclSetoffDTAARate": 0, "CurrYrCapGain": 0}
    zero_stcg_dtaa = {"CurrYearIncome": 0, "StclSetoff20Per": 0, "StclSetoff30Per": 0, "StclSetoffAppRate": 0, "CurrYrCapGain": 0}
    zero_ltcg_12_5 = {"CurrYearIncome": 0, "StclSetoff20Per": 0, "StclSetoff30Per": 0, "StclSetoffAppRate": 0, "StclSetoffDTAARate": 0, "LtclSetOffDTAARate": 0, "CurrYrCapGain": 0}
    zero_ltcg_dtaa = {"CurrYearIncome": 0, "StclSetoff20Per": 0, "StclSetoff30Per": 0, "StclSetoffAppRate": 0, "StclSetoffDTAARate": 0, "LtclSetOff12_5Per": 0, "CurrYrCapGain": 0}
    zero_setoff = {"StclSetoff20Per": 0, "StclSetoff30Per": 0, "StclSetoffAppRate": 0, "StclSetoffDTAARate": 0, "LtclSetOff12_5Per": 0, "LtclSetOffDTAARate": 0}
    return {
        "InLossSetOff": zero_setoff,
        "InStcg20Per": zero_stcg,
        "InStcg30Per": zero_stcg_30,
        "InStcgAppRate": zero_stcg_app,
        "InStcgDTAARate": zero_stcg_dtaa,
        "InLtcg12_5Per": zero_ltcg_12_5,
        "InLtcgDTAARate": zero_ltcg_dtaa,
        "TotLossSetOff": zero_setoff,
        "LossRemainSetOff": zero_setoff,
    }


def _build_accru_or_rec_of_cg() -> dict:
    """AccruOrRecOfCG — date range accrual/receipt breakdown (all zeroes for simple filings)."""
    zero_date_range = {"DateRange": {"Upto15Of6": 0, "Upto15Of9": 0, "Up16Of9To15Of12": 0, "Up16Of12To15Of3": 0, "Up16Of3To31Of3": 0}}
    return {
        "ShortTermUnder20Per": zero_date_range,
        "ShortTermUnder30Per": zero_date_range,
        "ShortTermUnderAppRate": zero_date_range,
        "ShortTermUnderDTAARate": zero_date_range,
        "LongTermUnder12_5Per": zero_date_range,
        "LongTermUnderDTAARate": zero_date_range,
    }


# ===========================================================================
# Schedule112A — Per-Transaction Equity LTCG
# ===========================================================================


def _build_schedule_112a(filing: TaxFiling) -> dict:
    """Schedule112A — per-ISIN transaction details for equity LTCG.

    If equity_transactions is empty, provides a summary entry.
    The user can fill detailed per-ISIN data via the portal.
    """
    cg = filing.capital_gains
    transactions = cg.equity_transactions

    if not transactions:
        # No per-transaction data — provide summary placeholder
        total_ltcg = int(cg.equity_ltcg + cg.mf_ltcg)
        if cg.rsu_is_ltcg:
            total_ltcg += int(max(0, cg.rsu_sale - cg.rsu_cost))

        if total_ltcg <= 0:
            return {
                "Schedule112ADtls": [],
                "SaleValue112A": 0,
                "CostAcqWithoutIndx112A": 0,
                "AcquisitionCost112A": 0,
                "LTCGBeforelowerB1B2112A": 0,
                "FairMktValueCapAst112A": 0,
                "ExpExclCnctTransfer112A": 0,
                "Deductions112A": 0,
                "Balance112A": 0,
                "TotalBalance112A": 0,
            }

        return {
            "Schedule112ADtls": [
                {
                    "ShareOnOrBefore": "AE",
                    "ISINCode": "INNOTREQUIRD",
                    "ShareUnitName": "CONSOLIDATED",
                    "NumSharesUnits": 0,
                    "SalePricePerShareUnit": 0,
                    "TotSaleValue": total_ltcg,
                    "CostAcqWithoutIndx": 0,
                    "AcquisitionCost": 0,
                    "LTCGBeforelowerB1B2": total_ltcg,
                    "FairMktValuePerShareunit": 0,
                    "TotFairMktValueCapAst": 0,
                    "ExpExclCnctTransfer": 0,
                    "TotalDeductions": min(total_ltcg, 125000),
                    "Balance": max(0, total_ltcg - 125000),
                }
            ],
            "SaleValue112A": total_ltcg,
            "CostAcqWithoutIndx112A": 0,
            "AcquisitionCost112A": 0,
            "LTCGBeforelowerB1B2112A": total_ltcg,
            "FairMktValueCapAst112A": 0,
            "ExpExclCnctTransfer112A": 0,
            "Deductions112A": min(total_ltcg, 125000),
            "Balance112A": max(0, total_ltcg - 125000),
            "TotalBalance112A": max(0, total_ltcg - 125000),
        }

    # Detailed per-ISIN entries
    entries = []
    tot_sale = 0
    tot_cost_without_indx = 0
    tot_acq_cost = 0
    tot_ltcg_before = 0
    tot_fmv = 0
    tot_exp = 0
    tot_deductions = 0
    tot_balance = 0

    for i, txn in enumerate(transactions, 1):
        sale_value = int(txn.get("sell_value", 0))
        cost = int(txn.get("cost", 0))
        fmv = int(txn.get("fmv_31jan2018", 0))
        gain = int(txn.get("gain", 0))
        entry = {
            "ShareOnOrBefore": "BE" if txn.get("acquired_before_31jan2018", False) else "AE",
            "ISINCode": txn.get("isin", "INNOTREQUIRD") or "INNOTREQUIRD",
            "ShareUnitName": txn.get("name", "CONSOLIDATED") or "CONSOLIDATED",
            "NumSharesUnits": txn.get("quantity", 0),
            "SalePricePerShareUnit": txn.get("sale_price_per_unit", 0),
            "TotSaleValue": sale_value,
            "CostAcqWithoutIndx": cost,
            "AcquisitionCost": cost,
            "LTCGBeforelowerB1B2": max(0, gain),
            "FairMktValuePerShareunit": txn.get("fmv_per_unit", 0),
            "TotFairMktValueCapAst": fmv,
            "ExpExclCnctTransfer": 0,
            "TotalDeductions": 0,
            "Balance": max(0, gain),
        }
        entries.append(entry)
        tot_sale += sale_value
        tot_cost_without_indx += cost
        tot_acq_cost += cost
        tot_ltcg_before += max(0, gain)
        tot_fmv += fmv
        tot_balance += max(0, gain)

    return {
        "Schedule112ADtls": entries,
        "SaleValue112A": tot_sale,
        "CostAcqWithoutIndx112A": tot_cost_without_indx,
        "AcquisitionCost112A": tot_acq_cost,
        "LTCGBeforelowerB1B2112A": tot_ltcg_before,
        "FairMktValueCapAst112A": tot_fmv,
        "ExpExclCnctTransfer112A": tot_exp,
        "Deductions112A": tot_deductions,
        "Balance112A": tot_balance,
        "TotalBalance112A": tot_balance,
    }


# ===========================================================================
# ScheduleOS — Other Sources
# ===========================================================================


def _build_schedule_os(filing: TaxFiling) -> dict:
    """ScheduleOS — income from other sources."""
    interest = filing.interest_income
    dividends = filing.dividend_income
    winnings = filing.winnings_income
    other = filing.other_income

    # Income taxable at slab rate
    savings_interest = int(interest.savings_interest + interest.po_savings_interest)
    fd_rd_interest = int(interest.fd_interest + interest.rd_interest)
    p2p_bond_interest = int(interest.p2p_interest + interest.bond_interest)
    epf_interest = int(interest.epf_interest)
    refund_interest = int(interest.refund_interest)
    other_interest = int(interest.other_interest)
    dividend_income = int(dividends.total)
    other_sources = int(other.other_sources)

    total_os_slab = (
        savings_interest + fd_rd_interest + p2p_bond_interest
        + epf_interest + refund_interest + other_interest
        + dividend_income + other_sources
    )

    # Income taxable at special rate (Section 115BB — winnings)
    winnings_total = int(winnings.total)

    return {
        "IncOthThanOwnRaceHorse": {
            "GrossIncChrgblTaxAtAppRate": total_os_slab,
            "DividendGross": dividend_income,
            "InterestGross": int(interest.total),
            "IntrstFrmSavingBank": savings_interest,
            "IntrstFrmTermDeposit": fd_rd_interest,
            "IntrstFrmIncmTaxRefund": refund_interest,
            "NatofPassThrghIncome": 0,
            "IntrstFrmOthers": other_interest + p2p_bond_interest + epf_interest,
            "RentFromMachPlantBldgs": 0,
            "Tot562x": 0,
            "Aggrtvaluewithoutcons562x": 0,
            "Immovpropwithoutcons562x": 0,
            "Immovpropinadeqcons562x": 0,
            "Anyotherpropwithoutcons562x": 0,
            "Anyotherpropinadeqcons562x": 0,
            "FamilyPension": 0,
            "AnyOtherIncome": other_sources,
            "IncChargeableSpecialRates": winnings_total,
            "LtryPzzlChrgblUs115BB": winnings_total,
            "IncChrgblUs115BBE": 0,
            "CashCreditsUs68": 0,
            "UnExplndInvstmntsUs69": 0,
            "UnExplndMoneyUs69A": 0,
            "UnDsclsdInvstmntsUs69B": 0,
            "UnExplndExpndtrUs69C": 0,
            "AmtBrwdRepaidOnHundiUs69D": 0,
            "OthersGross": 0,
            "PassThrIncOSChrgblSplRate": 0,
            "Deductions": {
                "Expenses": 0,
                "DeductionUs57iia": 0,
                "Depreciation": 0,
                "TotDeductions": 0,
            },
            "BalanceNoRaceHorse": total_os_slab,
            "IncomeNotified89AOS": 0,
            "TaxAccumulatedBalRecPF": {
                "TotalIncomeBenefit": 0,
                "TotalTaxBenefit": 0,
            },
        },
        "IncFrmLottery": _zero_date_range(),
        "DividendIncUs115BBDA": _zero_date_range(),
        "DividendIncUs115BBDAaiii": _zero_date_range(),
        "DividendIncUs115A1ai": _zero_date_range(),
        "DividendIncUs115AC": _zero_date_range(),
        "DividendIncUs115ACA": _zero_date_range(),
        "DividendIncUs115AD1i": _zero_date_range(),
        "DividendDTAA": _zero_date_range(),
        "NOT89A": _zero_date_range(),
        "IncChargeable": total_os_slab + winnings_total,
    }


# ===========================================================================
# ScheduleBP — Business/Professional Income
# ===========================================================================


def _build_schedule_bp(filing: TaxFiling) -> dict:
    """ScheduleBP — business/professional income.

    Covers:
    - F&O derivatives (non-speculative business income)
    - Freelance income under 44ADA (presumptive taxation)
    """
    cg = filing.capital_gains
    freelance = filing.freelance_income

    fno_profit = int(cg.fno_profit)
    fno_turnover = int(cg.fno_turnover)

    # Freelance under 44ADA
    freelance_receipts = int(freelance.gross_receipts)
    freelance_profit = int(freelance.taxable_profit)

    total_bp = fno_profit + freelance_profit

    result = {
        "NatOfBus44ADA": [],
        "ProfitFromFnO": {
            "Turnover": fno_turnover,
            "GrossProfit": fno_profit,
            "NetProfit": fno_profit,
            "NatureOfBusiness": "F&O/Derivatives",
            "TradingCode": "16019",  # CBDT code for derivatives
        },
        "TotalBPIncome": total_bp,
    }

    if freelance_receipts > 0:
        result["NatOfBus44ADA"] = [
            {
                "CodeADA": "16010",  # Consulting / professional services
                "NatureOfBusiness": "Professional services (44ADA presumptive)",
                "GrossReceipts": freelance_receipts,
                "ProfitUs44ADA": freelance_profit,
                "ProfitPercentage": 50.0 if freelance.use_presumptive else 0,
            }
        ]

    # Audit flag (u/s 44AB)
    # Required if F&O turnover > ₹10 Cr, or > ₹2 Cr with loss/profit < 6%
    audit_required = False
    if fno_turnover > 100000000:  # > ₹10 Cr
        audit_required = True
    elif fno_turnover > 20000000 and fno_profit < 0:  # > ₹2 Cr with loss
        audit_required = True

    result["AuditRequired44AB"] = "Y" if audit_required else "N"

    return result


# ===========================================================================
# ScheduleVDA — Virtual Digital Assets (Crypto)
# ===========================================================================


def _build_schedule_vda(filing: TaxFiling) -> dict:
    """ScheduleVDA — income from Virtual Digital Assets (Section 115BBH).

    Flat 30% tax. No deductions except cost of acquisition.
    No set-off against other income.
    """
    crypto = filing.crypto_income

    if crypto.sale_value <= 0:
        return {
            "ScheduleVDADtls": [],
            "TotIncCapGain": 0,
        }

    taxable_gain = int(crypto.taxable_gain)

    return {
        "ScheduleVDADtls": [
            {
                "DateofAcquisition": "2025-04-01",
                "DateofTransfer": "2026-03-01",
                "HeadUndIncTaxed": "115BBH",
                "AcquisitionCost": int(crypto.cost_of_acquisition),
                "ConsidReceived": int(crypto.sale_value),
                "IncomeFromVDA": taxable_gain,
            }
        ],
        "TotIncCapGain": taxable_gain,
    }


# ===========================================================================
# ScheduleVIA — Chapter VI-A Deductions
# ===========================================================================


def _build_schedule_via(filing: TaxFiling, regime: TaxRegime) -> dict:
    """ScheduleVIA — Chapter VI-A deductions.

    Under new regime, only 80CCD(2) employer NPS is allowed.
    Under old regime, full deductions.
    """
    deductions = filing.deductions

    if regime == TaxRegime.NEW:
        employer_nps = int(deductions.employer_nps_80ccd2)
        via_data = {
            "Section80CCDEmployer": employer_nps,
            "Section80D": 0,
            "Section80G": 0,
            "Section80GGA": 0,
            "TotalChapVIADeductions": employer_nps,
        }
        return {
            "UsrDeductUndChapVIA": via_data,
            "DeductUndChapVIA": via_data,
        }

    # Old regime — full deductions
    sec_80c = min(int(deductions.sec_80c_total), 150000)
    sec_80ccd_1b = min(int(deductions.nps_additional), 50000)
    sec_80ccd_employer = int(deductions.employer_nps_80ccd2)
    sec_80d = int(deductions.self_premium + deductions.parents_premium + deductions.preventive_health)
    sec_80dd = int(deductions.disability_dependent)
    sec_80ddb = int(deductions.specified_disease)
    sec_80e = int(deductions.education_loan_interest)
    sec_80eeb = min(int(deductions.ev_loan_interest), 150000)
    sec_80g = int(deductions.donations_100_pct + (deductions.donations_50_pct * 0.50))
    sec_80gg = 0
    if deductions.rent_80gg_monthly > 0:
        rent_paid = deductions.rent_80gg_monthly * deductions.rent_80gg_months
        sec_80gg = int(min(rent_paid, 60000))  # Simplified cap
    sec_80tta = min(int(deductions.savings_interest_deduction), 10000)
    sec_80u = int(deductions.disability_self)

    total = (
        sec_80c + sec_80ccd_1b + sec_80ccd_employer + sec_80d
        + sec_80dd + sec_80ddb + sec_80e + sec_80eeb + sec_80g
        + sec_80gg + sec_80tta + sec_80u
    )

    via_data = {
        "Section80C": sec_80c,
        "Section80CCC": 0,
        "Section80CCDEmployeeOrSE": 0,
        "Section80CCD1B": sec_80ccd_1b,
        "Section80CCDEmployer": sec_80ccd_employer,
        "Section80D": sec_80d,
        "Section80DD": sec_80dd,
        "Section80DDB": sec_80ddb,
        "Section80E": sec_80e,
        "Section80EE": 0,
        "Section80EEA": 0,
        "Section80EEB": sec_80eeb,
        "Section80G": sec_80g,
        "Section80GG": sec_80gg,
        "Section80GGA": 0,
        "Section80GGC": 0,
        "Section80U": sec_80u,
        "Section80TTA": sec_80tta,
        "Section80TTB": 0,
        "TotalChapVIADeductions": total,
    }

    return {
        "UsrDeductUndChapVIA": via_data,
        "DeductUndChapVIA": via_data,
    }


# ===========================================================================
# ScheduleCYLA — Current Year Loss Adjustment
# ===========================================================================


def _build_schedule_cyla(filing: TaxFiling, computation: TaxComputation) -> dict:
    """ScheduleCYLA — set off of current year losses against income."""
    salary = int(computation.gross_total_income)
    hp_income = int(filing.house_property.net_income) if filing.house_property.properties else 0
    equity_stcg = int(filing.capital_gains.equity_stcg + filing.capital_gains.mf_stcg)
    equity_ltcg = int(max(0, filing.capital_gains.equity_ltcg + filing.capital_gains.mf_ltcg - 125000))
    os_income = int(filing.interest_income.total + filing.dividend_income.total + filing.other_income.other_sources)

    def _inc_cyla(amount: int) -> dict:
        return {
            "IncOfCurYrUnderThatHead": max(0, amount),
            "HPlossCurYrSetoff": 0,
            "OthSrcLossNoRaceHorseSetoff": 0,
            "IncOfCurYrAfterSetOff": max(0, amount),
        }

    def _hp_inc_cyla(amount: int) -> dict:
        return {
            "IncOfCurYrUnderThatHead": max(0, amount),
            "OthSrcLossNoRaceHorseSetoff": 0,
            "IncOfCurYrAfterSetOff": max(0, amount),
        }

    def _oth_src_inc_cyla(amount: int) -> dict:
        return {
            "IncOfCurYrUnderThatHead": max(0, amount),
            "HPlossCurYrSetoff": 0,
            "IncOfCurYrAfterSetOff": max(0, amount),
        }

    return {
        "Salary": {"IncCYLA": _inc_cyla(salary)},
        "HP": {"IncCYLA": _hp_inc_cyla(hp_income)},
        "STCG20Per": {"IncCYLA": _inc_cyla(equity_stcg)},
        "STCG30Per": {"IncCYLA": _inc_cyla(0)},
        "STCGAppRate": {"IncCYLA": _inc_cyla(0)},
        "STCGDTAARate": {"IncCYLA": _inc_cyla(0)},
        "LTCG12_5Per": {"IncCYLA": _inc_cyla(equity_ltcg)},
        "LTCGDTAARate": {"IncCYLA": _inc_cyla(0)},
        "OthSrcExclRaceHorse": {"IncCYLA": _oth_src_inc_cyla(os_income)},
        "OthSrcRaceHorse": {"IncCYLA": _inc_cyla(0)},
        "IncOSDTAA": {"IncCYLA": _inc_cyla(0)},
        "TotalCurYr": {
            "TotHPlossCurYr": 0,
            "TotOthSrcLossNoRaceHorse": 0,
        },
        "TotalLossSetOff": {
            "TotHPlossCurYrSetoff": 0,
            "TotOthSrcLossNoRaceHorseSetoff": 0,
        },
        "LossRemAftSetOff": {
            "BalHPlossCurYrAftSetoff": 0,
            "BalOthSrcLossNoRaceHorseAftSetoff": 0,
        },
    }


# ===========================================================================
# ScheduleBFLA — Brought Forward Loss Adjustment
# ===========================================================================


def _build_schedule_bfla(filing: TaxFiling, computation: TaxComputation) -> dict:
    """ScheduleBFLA — set off of brought forward losses from prior years."""
    salary = int(computation.gross_total_income)
    equity_stcg = int(filing.capital_gains.equity_stcg + filing.capital_gains.mf_stcg)
    equity_ltcg = int(max(0, filing.capital_gains.equity_ltcg + filing.capital_gains.mf_ltcg - 125000))
    os_income = int(filing.interest_income.total + filing.dividend_income.total + filing.other_income.other_sources)

    def _inc_bfla(amount: int) -> dict:
        return {
            "IncOfCurYrUndHeadFromCYLA": max(0, amount),
            "BFlossPrevYrUndSameHeadSetoff": 0,
            "IncOfCurYrAfterSetOffBFLosses": max(0, amount),
        }

    def _salary_oth_src_inc_bfla(amount: int) -> dict:
        return {
            "IncOfCurYrUndHeadFromCYLA": max(0, amount),
            "IncOfCurYrAfterSetOffBFLosses": max(0, amount),
        }

    return {
        "Salary": {"IncBFLA": _salary_oth_src_inc_bfla(salary)},
        "HP": {"IncBFLA": _inc_bfla(0)},
        "STCG20Per": {"IncBFLA": _inc_bfla(equity_stcg)},
        "STCG30Per": {"IncBFLA": _inc_bfla(0)},
        "STCGAppRate": {"IncBFLA": _inc_bfla(0)},
        "STCGDTAARate": {"IncBFLA": _inc_bfla(0)},
        "LTCG12_5Per": {"IncBFLA": _inc_bfla(equity_ltcg)},
        "LTCGDTAARate": {"IncBFLA": _inc_bfla(0)},
        "OthSrcExclRaceHorse": {"IncBFLA": _salary_oth_src_inc_bfla(os_income)},
        "OthSrcRaceHorse": {"IncBFLA": _inc_bfla(0)},
        "IncOSDTAA": {"IncBFLA": _salary_oth_src_inc_bfla(0)},
        "TotalBFLossSetOff": {
            "TotBFLossSetoff": 0,
        },
        "IncomeOfCurrYrAftCYLABFLA": int(computation.gross_total_income),
    }


# ===========================================================================
# PartB_TI — Total Income Computation
# ===========================================================================


def _build_part_b_ti(
    filing: TaxFiling,
    computation: TaxComputation,
    regime: TaxRegime,
) -> dict:
    """PartB-TI — computation of total income (schema key is PartB-TI with hyphen)."""
    salary_income = int(computation.gross_total_income)
    hp_income = int(filing.house_property.net_income) if filing.house_property.properties else 0

    # Capital gains breakdown
    equity_stcg = int(filing.capital_gains.equity_stcg + filing.capital_gains.mf_stcg)
    stcg_app_rate = int(filing.capital_gains.fno_profit) if hasattr(filing.capital_gains, 'fno_profit') else 0
    debt_stcg = int(filing.capital_gains.debt_stcg)
    equity_ltcg = int(max(0, filing.capital_gains.equity_ltcg + filing.capital_gains.mf_ltcg - 125000))
    property_ltcg = int(filing.capital_gains.property_ltcg + filing.capital_gains.debt_ltcg)
    total_stcg = equity_stcg + debt_stcg + stcg_app_rate
    total_ltcg = equity_ltcg + property_ltcg
    cg_total = total_stcg + total_ltcg
    crypto_vda = int(filing.crypto_income.taxable_gain) if hasattr(filing, 'crypto_income') else 0

    # Other sources
    os_normal = int(filing.interest_income.total + filing.dividend_income.total + filing.other_income.other_sources)
    os_spl_rate = int(filing.winnings_income.total) if hasattr(filing, 'winnings_income') else 0
    os_total = os_normal + os_spl_rate

    # Total income from all heads
    total_ti = int(salary_income + hp_income + cg_total + crypto_vda + os_total)

    # Income chargeable at special rates (STCG 111A + LTCG 112A + crypto + winnings)
    inc_spl_rate = equity_stcg + equity_ltcg + crypto_vda + os_spl_rate

    return {
        "Salaries": int(computation.gross_total_income),
        "IncomeFromHP": max(0, hp_income),
        "CapGain": {
            "ShortTerm": {
                "ShortTerm20Per": equity_stcg,
                "ShortTerm30Per": 0,
                "ShortTermAppRate": stcg_app_rate + debt_stcg,
                "ShortTermSplRateDTAA": 0,
                "TotalShortTerm": total_stcg,
            },
            "LongTerm": {
                "LongTerm12_5Per": equity_ltcg + property_ltcg,
                "LongTermSplRateDTAA": 0,
                "TotalLongTerm": total_ltcg,
            },
            "ShortTermLongTermTotal": cg_total,
            "CapGains30Per115BBH": crypto_vda,
            "TotalCapGains": cg_total + crypto_vda,
        },
        "IncFromOS": {
            "OtherSrcThanOwnRaceHorse": os_normal,
            "IncChargblSplRate": os_spl_rate,
            "FromOwnRaceHorse": 0,
            "TotIncFromOS": os_total,
        },
        "TotalTI": total_ti,
        "CurrentYearLoss": 0,
        "BalanceAfterSetoffLosses": total_ti,
        "BroughtFwdLossesSetoff": 0,
        "GrossTotalIncome": int(computation.gross_total_income),
        "IncChargeTaxSplRate111A112": inc_spl_rate,
        "DeductionsUnderScheduleVIA": int(computation.total_deductions),
        "TotalIncome": int(computation.taxable_income),
        "IncChargeableTaxSplRates": inc_spl_rate,
        "NetAgricultureIncomeOrOtherIncomeForRate": 0,
        "AggregateIncome": int(computation.taxable_income),
        "LossesOfCurrentYearCarriedFwd": 0,
        "DeemedIncomeUs115JC": 0,
    }


# ===========================================================================
# PartB_TTI — Tax Computation on Total Income
# ===========================================================================


def _build_part_b_tti(filing: TaxFiling, computation: TaxComputation) -> dict:
    """PartB_TTI — final tax computation and liability."""
    tax_on_income = int(computation.tax_on_income)
    rebate = int(computation.rebate_87a)
    tax_after_rebate = max(0, tax_on_income - rebate)
    surcharge = int(computation.surcharge)
    cess = int(computation.cess)
    gross_tax_liability = tax_after_rebate + surcharge + cess
    total_tax_liability = int(computation.total_tax_liability)

    # Taxes paid
    tds_salary = int(filing.salary.tds_deducted)
    tds_non_salary = int(filing.tds_non_salary)
    tcs = int(filing.tcs)
    advance_tax = int(filing.advance_tax_paid)
    self_assessment = int(filing.self_assessment_tax_paid)
    total_taxes_paid = tds_salary + tds_non_salary + tcs + advance_tax + self_assessment

    balance = total_tax_liability - total_taxes_paid
    refund_due = int(abs(balance)) if balance < 0 else 0
    bal_payable = int(balance) if balance > 0 else 0

    return {
        "TaxPayDeemedTotIncUs115JC": 0,
        "Surcharge": surcharge,
        "HealthEduCess": cess,
        "TotalTaxPayablDeemedTotInc": 0,
        "AssetOutIndiaFlag": "YES" if filing.foreign_assets.has_any_assets else "NO",
        "ComputationOfTaxLiability": {
            "TaxPayableOnTI": {
                "TaxAtNormalRatesOnAggrInc": tax_on_income,
                "TaxAtSpecialRates": 0,
                "RebateOnAgriInc": 0,
                "TaxPayableOnTotInc": tax_on_income,
            },
            "Rebate87A": rebate,
            "TaxPayableOnRebate": tax_after_rebate,
            "Surcharge25ofSI": 0,
            "SurchargeOnAboveCrore": surcharge,
            "Surcharge25ofSIBeforeMarginal": 0,
            "SurchargeOnAboveCroreBeforeMarginal": surcharge,
            "TotalSurcharge": surcharge,
            "EducationCess": cess,
            "GrossTaxLiability": gross_tax_liability,
            "GrossTaxPayable": total_tax_liability,
            "CreditUS115JD": 0,
            "TaxPayAfterCreditUs115JD": total_tax_liability,
            "TaxRelief": {
                "Section89": 0,
                "Section90": 0,
                "Section91": 0,
                "TotTaxRelief": 0,
            },
            "NetTaxLiability": total_tax_liability,
            "IntrstPay": {
                "IntrstPayUs234A": 0,
                "IntrstPayUs234B": 0,
                "IntrstPayUs234C": 0,
                "LateFilingFee234F": 0,
                "TotalIntrstPay": 0,
            },
            "AggregateTaxInterestLiability": total_tax_liability,
        },
        "TaxPaid": {
            "TaxesPaid": {
                "AdvanceTax": advance_tax,
                "TDS": tds_salary + tds_non_salary,
                "TCS": tcs,
                "SelfAssessmentTax": self_assessment,
                "TotalTaxesPaid": total_taxes_paid,
            },
            "BalTaxPayable": bal_payable,
        },
        "Refund": {
            "RefundDue": refund_due,
            "BankAccountDtls": _build_bank_details(filing),
        },
    }


# ===========================================================================
# ScheduleTDS — TDS Details
# ===========================================================================


def _build_schedule_tds1(filing: TaxFiling) -> dict:
    """ScheduleTDS1 — TDS on salary (per-employer)."""
    salary = filing.salary
    employers = filing.employer_salaries if filing.employer_salaries else ([salary] if salary.tds_deducted > 0 else [])

    tds_entries = []
    for emp in employers:
        if emp.tds_deducted > 0 or emp.gross_salary > 0:
            tds_entries.append({
                "EmployerOrDeductorOrCollectDetl": {
                    "TAN": emp.employer_tan or "DELA00000A",
                    "EmployerOrDeductorOrCollecterName": emp.employer_name or "Employer",
                },
                "IncChrgSal": int(emp.gross_salary),
                "TotalTDSSal": int(emp.tds_deducted),
            })

    total_tds_salary = sum(e["TotalTDSSal"] for e in tds_entries)

    result = {"TotalTDSonSalaries": total_tds_salary}
    if tds_entries:
        result["TDSonSalary"] = tds_entries
    return result


def _build_schedule_tds2(filing: TaxFiling) -> dict:
    """ScheduleTDS2 — TDS on income other than salary."""
    tds_entries = []

    if filing.tds_non_salary > 0:
        tds_entries.append({
            "TDSCreditName": "S",
            "TANOfDeductor": "DELA00000A",
            "TDSSection": "94A",
            "TaxDeductCreditDtls": {
                "TaxClaimedOwnHands": int(filing.tds_non_salary),
            },
            "AmtCarriedFwd": 0,
        })

    result = {"TotalTDSonOthThanSals": int(filing.tds_non_salary)}
    if tds_entries:
        result["TDSOthThanSalaryDtls"] = tds_entries
    return result


def _build_schedule_si(filing: TaxFiling, computation: TaxComputation) -> dict:
    """ScheduleSI — income chargeable at special rates."""
    entries = []

    # Equity STCG @ 20% (Section 111A)
    equity_stcg = int(filing.capital_gains.equity_stcg + filing.capital_gains.mf_stcg)
    if equity_stcg > 0:
        entries.append({
            "SecCode": "1A",
            "SplRatePercent": 20,
            "SplRateInc": equity_stcg,
            "SplRateIncTax": int(equity_stcg * 0.20),
        })

    # Equity LTCG @ 12.5% (Section 112A)
    equity_ltcg = int(max(0, filing.capital_gains.equity_ltcg + filing.capital_gains.mf_ltcg - 125000))
    if equity_ltcg > 0:
        entries.append({
            "SecCode": "2A",
            "SplRatePercent": 12.5,
            "SplRateInc": equity_ltcg,
            "SplRateIncTax": int(equity_ltcg * 0.125),
        })

    # Property/other LTCG @ 12.5% (Section 112)
    other_ltcg = int(filing.capital_gains.property_ltcg + filing.capital_gains.debt_ltcg)
    if other_ltcg > 0:
        entries.append({
            "SecCode": "21",
            "SplRatePercent": 12.5,
            "SplRateInc": other_ltcg,
            "SplRateIncTax": int(other_ltcg * 0.125),
        })

    # Crypto/VDA @ 30% (Section 115BBH)
    crypto_gain = int(filing.crypto_income.taxable_gain)
    if crypto_gain > 0:
        entries.append({
            "SecCode": "5BBH",
            "SplRatePercent": 30,
            "SplRateInc": crypto_gain,
            "SplRateIncTax": int(crypto_gain * 0.30),
        })

    # Winnings @ 30% (Section 115BB)
    winnings = int(filing.winnings_income.total)
    if winnings > 0:
        entries.append({
            "SecCode": "5BB",
            "SplRatePercent": 30,
            "SplRateInc": winnings,
            "SplRateIncTax": int(winnings * 0.30),
        })

    tot_inc = sum(e["SplRateInc"] for e in entries)
    tot_tax = sum(e["SplRateIncTax"] for e in entries)

    result = {
        "TotSplRateInc": tot_inc,
        "TotSplRateIncTax": tot_tax,
    }
    if entries:
        result["SplCodeRateTax"] = entries
    return result


# ===========================================================================
# ScheduleIT — Advance Tax and Self-Assessment Tax
# ===========================================================================


def _build_schedule_it(filing: TaxFiling) -> dict:
    """ScheduleIT — advance tax and self-assessment tax payments."""
    entries = []

    if filing.advance_tax_paid > 0:
        entries.append({
            "BSRCode": "0000000",
            "DateDep": "2025-12-15",
            "SrlNoOfChaln": 0,
            "Amt": int(filing.advance_tax_paid),
        })

    if filing.self_assessment_tax_paid > 0:
        entries.append({
            "BSRCode": "0000000",
            "DateDep": "2026-06-30",
            "SrlNoOfChaln": 0,
            "Amt": int(filing.self_assessment_tax_paid),
        })

    total = int(filing.advance_tax_paid + filing.self_assessment_tax_paid)

    result = {"TotalTaxPayments": total}
    if entries:
        result["TaxPayment"] = entries
    return result


# ===========================================================================
# Verification
# ===========================================================================


def _build_verification(filing: TaxFiling) -> dict:
    """Verification — declaration details."""
    pi = filing.personal_info
    return {
        "Declaration": {
            "AssesseeVerName": pi.name or " ",
            "FatherName": " ",
            "AssesseeVerPAN": pi.pan or "AAAAA0000A",
        },
        "Capacity": "S",  # Self
        "Place": pi.city or " ",
        "Date": date.today().strftime("%Y-%m-%d"),
    }


# ===========================================================================
# Utility Helpers
# ===========================================================================


# ===========================================================================
# ScheduleFA — Foreign Assets Disclosure
# ===========================================================================


def _build_schedule_fa(filing: TaxFiling) -> dict:
    """ScheduleFA — disclosure of foreign assets held during the year.

    Mandatory for Resident & Ordinarily Resident (ROR) taxpayers who held
    any foreign assets during CY 2025 (Jan 1 - Dec 31).
    Non-disclosure penalty: ₹10 lakh per year under Black Money Act, 2015.
    """
    fa = filing.foreign_assets
    if not fa.has_any_assets:
        return {
            "DetailsForiegnBank": [],
            "DtlsForeignCustodialAcc": [],
            "DtlsForeignEquityDebtInterest": [],
            "DtlsForeignCashValueInsurance": [],
            "DetailsFinancialInterest": [],
            "DetailsImmovableProperty": [],
            "DetailsOthAssets": [],
            "DetailsOfAccntsHvngSigningAuth": [],
            "DetailsOfTrustOutIndiaTrustee": [],
            "DetailsOfOthSourcesIncOutsideIndia": [],
        }

    # Table A1: Foreign bank accounts
    bank_accounts = []
    for acct in fa.bank_accounts:
        bank_accounts.append({
            "CountryName": acct.country_name or "United States",
            "CountryCodeExcludingIndia": _fa_country_code(acct.country_code),
            "Bankname": acct.bank_name or " ",
            "AddressOfBank": acct.bank_address or " ",
            "ZipCode": acct.zip_code or "00000",
            "ForeignAccountNumber": acct.account_number or " ",
            "OwnerStatus": acct.owner_status or "OWNER",
            "AccOpenDate": acct.account_open_date or "2020-01-01",
            "PeakBalanceDuringYear": int(acct.peak_balance),
            "ClosingBalance": int(acct.closing_balance),
            "IntrstAccured": int(acct.interest_accrued),
        })

    # Table A2: Foreign custodial accounts (brokerage)
    custodial_accounts = []
    for acct in fa.custodial_accounts:
        custodial_accounts.append({
            "CountryName": acct.country_name or "United States",
            "CountryCodeExcludingIndia": _fa_country_code(acct.country_code),
            "FinancialInstName": acct.institution_name or " ",
            "FinancialInstAddress": acct.institution_address or " ",
            "ZipCode": acct.zip_code or "00000",
            "AccountNumber": acct.account_number or " ",
            "Status": acct.status or "OWNER",
            "AccOpenDate": acct.account_open_date or "2020-01-01",
            "PeakBalanceDuringPeriod": int(acct.peak_balance),
            "ClosingBalance": int(acct.closing_balance),
            "GrossAmtPaidCredited": int(acct.gross_amount_paid_credited),
            "NatureOfAmount": acct.nature_of_amount or "N",
        })

    # Table A3: Foreign equity/debt interest
    equity_debt = []
    for entry in fa.equity_debt_interests:
        equity_debt.append({
            "CountryName": entry.country_name or "United States",
            "CountryCodeExcludingIndia": _fa_country_code(entry.country_code),
            "NameOfEntity": entry.name_of_entity or " ",
            "AddressOfEntity": entry.address_of_entity or " ",
            "ZipCode": entry.zip_code or "00000",
            "NatureOfEntity": entry.nature_of_entity or "Equity Shares",
            "InterestAcquiringDate": entry.date_acquired or "2020-01-01",
            "InitialValOfInvstmnt": int(entry.initial_value),
            "PeakBalanceDuringPeriod": int(entry.peak_balance),
            "ClosingBalance": int(entry.closing_balance),
            "TotGrossAmtPaidCredited": int(entry.total_gross_amount_paid),
            "TotGrossProceeds": int(entry.total_gross_proceeds),
        })

    # Table A4: Foreign cash value insurance
    insurance = []
    for ins in fa.cash_value_insurance:
        insurance.append({
            "CountryName": ins.country_name or " ",
            "CountryCodeExcludingIndia": _fa_country_code(ins.country_code),
            "FinancialInstName": ins.institution_name or " ",
            "FinancialInstAddress": ins.institution_address or " ",
            "ZipCode": ins.zip_code or "00000",
            "ContractDate": ins.contract_date or "2020-01-01",
            "CashValOrSurrenderVal": int(ins.cash_value_or_surrender_value),
            "TotGrossAmtPaidCredited": int(ins.total_gross_amount_paid),
        })

    # Table B1: Financial interest in foreign entity
    financial_interests = []
    for fi in fa.financial_interests:
        financial_interests.append({
            "CountryName": fi.country_name or " ",
            "CountryCodeExcludingIndia": _fa_country_code(fi.country_code),
            "ZipCode": fi.zip_code or "00000",
            "NatureOfEntity": fi.nature_of_entity or "Company",
            "NameOfEntity": fi.name_of_entity or " ",
            "AddressOfEntity": fi.address_of_entity or " ",
            "NatureOfInt": fi.nature_of_interest or "DIRECT",
            "DateHeld": fi.date_held or "2020-01-01",
            "TotalInvestment": int(fi.total_investment),
            "IncFromInt": int(fi.income_from_interest),
            "NatureOfInc": fi.nature_of_income or "Dividend",
            "IncTaxAmt": int(fi.income_tax_amount),
            "IncTaxSch": fi.income_tax_schedule or "NI",
            "IncTaxSchNo": fi.income_tax_schedule_no or "NA",
        })

    # Table B2: Immovable property
    immovable = []
    for prop in fa.immovable_properties:
        immovable.append({
            "CountryName": prop.country_name or " ",
            "CountryCodeExcludingIndia": _fa_country_code(prop.country_code),
            "ZipCode": prop.zip_code or "00000",
            "AddressOfProperty": prop.address_of_property or " ",
            "Ownership": prop.ownership or "DIRECT",
            "DateOfAcq": prop.date_of_acquisition or "2020-01-01",
            "TotalInvestment": int(prop.total_investment),
            "IncDrvProperty": int(prop.income_from_property),
            "NatureOfInc": prop.nature_of_income or "Rental",
            "IncTaxAmt": int(prop.income_tax_amount),
            "IncTaxSch": prop.income_tax_schedule or "NI",
            "IncTaxSchNo": prop.income_tax_schedule_no or "NA",
        })

    # Table B3: Other assets
    other_assets = []
    for oa in fa.other_assets:
        other_assets.append({
            "CountryName": oa.country_name or " ",
            "CountryCodeExcludingIndia": _fa_country_code(oa.country_code),
            "ZipCode": oa.zip_code or "00000",
            "NatureOfAsset": oa.nature_of_asset or "Other capital asset",
            "Ownership": oa.ownership or "DIRECT",
            "DateOfAcq": oa.date_of_acquisition or "2020-01-01",
            "TotalInvestment": int(oa.total_investment),
            "IncDrvAsset": int(oa.income_from_asset),
            "NatureOfInc": oa.nature_of_income or "Capital Gains",
            "IncTaxAmt": int(oa.income_tax_amount),
            "IncTaxSch": oa.income_tax_schedule or "NI",
            "IncTaxSchNo": oa.income_tax_schedule_no or "NA",
        })

    # Table C: Signing authority
    signing_auth = []
    for sa in fa.signing_authority_accounts:
        signing_auth.append({
            "NameOfInstitution": sa.institution_name or " ",
            "AddressOfInstitution": sa.institution_address or " ",
            "CountryName": sa.country_name or " ",
            "CountryCodeExcludingIndia": _fa_country_code(sa.country_code),
            "ZipCode": sa.zip_code or "00000",
            "NameMentionedInAccnt": sa.name_in_account or " ",
            "InstitutionAccountNumber": sa.account_number or " ",
            "PeakBalanceOrInvestment": int(sa.peak_balance),
            "IncAccuredTaxFlag": sa.income_accrued_flag or "N",
        })

    # Table D: Trusts
    trusts = []
    for t in fa.trusts:
        trusts.append({
            "CountryName": t.country_name or " ",
            "CountryCodeExcludingIndia": _fa_country_code(t.country_code),
            "ZipCode": t.zip_code or "00000",
            "NameOfTrust": t.name_of_trust or " ",
            "AddressOfTrust": t.address_of_trust or " ",
            "NameOfOtherTrustees": t.name_of_other_trustees or " ",
            "AddressOfOtherTrustees": t.address_of_other_trustees or " ",
            "NameOfSettlor": t.name_of_settlor or " ",
            "AddressOfSettlor": t.address_of_settlor or " ",
            "NameOfBeneficiaries": t.name_of_beneficiaries or " ",
            "AddressOfBeneficiaries": t.address_of_beneficiaries or " ",
            "DateHeld": t.date_held or "2020-01-01",
            "IncDrvTaxFlag": t.income_derived_flag or "N",
        })

    # Table E: Other income from sources outside India
    other_income = []
    for oi in fa.other_income:
        other_income.append({
            "CountryName": oi.country_name or " ",
            "CountryCodeExcludingIndia": _fa_country_code(oi.country_code),
            "ZipCode": oi.zip_code or "00000",
            "NameOfPerson": oi.name_of_person or " ",
            "AddressOfPerson": oi.address_of_person or " ",
            "IncDerived": int(oi.income_derived),
            "NatureOfInc": oi.nature_of_income or "Other",
            "IncDrvTaxFlag": oi.income_taxable_flag or "Y",
            "IncOfferedAmt": int(oi.income_offered_amount),
            "IncOfferedSch": oi.income_offered_schedule or "OS",
            "IncOfferedSchNo": oi.income_offered_schedule_no or "Schedule OS",
        })

    return {
        "DetailsForiegnBank": bank_accounts,
        "DtlsForeignCustodialAcc": custodial_accounts,
        "DtlsForeignEquityDebtInterest": equity_debt,
        "DtlsForeignCashValueInsurance": insurance,
        "DetailsFinancialInterest": financial_interests,
        "DetailsImmovableProperty": immovable,
        "DetailsOthAssets": other_assets,
        "DetailsOfAccntsHvngSigningAuth": signing_auth,
        "DetailsOfTrustOutIndiaTrustee": trusts,
        "DetailsOfOthSourcesIncOutsideIndia": other_income,
    }


# ===========================================================================
# ScheduleFSI — Foreign Source Income
# ===========================================================================


def _build_schedule_fsi(filing: TaxFiling) -> dict | None:
    """ScheduleFSI — income from sources outside India (country-wise).

    Reports how foreign income maps to Indian income heads (salary, HP, CG, OS).
    Required when foreign assets generate taxable income.
    Returns None when there is no foreign income (schedule is optional).
    """
    fa = filing.foreign_assets
    if not fa.has_any_assets:
        return None

    # Aggregate foreign income from other_income entries (Table E)
    country_income: dict[str, dict] = {}
    for oi in fa.other_income:
        if oi.income_derived <= 0:
            continue
        country = oi.country_code or "US"
        if country not in country_income:
            country_income[country] = {
                "country_name": oi.country_name or "United States",
                "salary": 0, "hp": 0, "cg": 0, "os": 0,
            }
        sch = oi.income_offered_schedule
        if sch == "SA":
            country_income[country]["salary"] += oi.income_offered_amount
        elif sch == "HP":
            country_income[country]["hp"] += oi.income_offered_amount
        elif sch == "CG":
            country_income[country]["cg"] += oi.income_offered_amount
        else:
            country_income[country]["os"] += oi.income_offered_amount

    if not country_income:
        return None

    entries = []
    for code, data in country_income.items():
        total = data["salary"] + data["hp"] + data["cg"] + data["os"]
        entries.append({
            "CountryName": data["country_name"],
            "CountryCodeExcludingIndia": _fa_country_code(code),
            "TaxIdentificationNo": "NA",
            "IncFromSal": {"IncFrmOutsideInd": int(data["salary"]), "TaxPaidOutsideInd": 0, "TaxReliefOutsideInd": 0},
            "IncFromHP": {"IncFrmOutsideInd": int(data["hp"]), "TaxPaidOutsideInd": 0, "TaxReliefOutsideInd": 0},
            "IncCapGain": {"IncFrmOutsideInd": int(data["cg"]), "TaxPaidOutsideInd": 0, "TaxReliefOutsideInd": 0},
            "IncOthSrc": {"IncFrmOutsideInd": int(data["os"]), "TaxPaidOutsideInd": 0, "TaxReliefOutsideInd": 0},
            "TotalCountryWise": {
                "IncFrmOutsideInd": int(total),
                "TaxPaidOutsideInd": 0,
                "TaxReliefOutsideInd": 0,
            },
        })

    return {"ScheduleFSIDtls": entries}


# ===========================================================================
# ScheduleTR1 — Tax Relief (DTAA)
# ===========================================================================


def _build_schedule_tr(filing: TaxFiling) -> dict:
    """ScheduleTR1 — tax relief for taxes paid outside India.

    For US stocks: 25% withholding on dividends is claimable under India-US DTAA.
    Relief = lower of (foreign tax paid, Indian tax on that income).
    """
    # Currently a stub — DTAA relief tracking will be added as a follow-up
    return {
        "ScheduleTR": [],
        "TotalTaxPaidOutsideIndia": 0,
        "TotalTaxReliefOutsideIndia": 0,
        "TaxReliefOutsideIndiaDTAA": 0,
        "TaxReliefOutsideIndiaNotDTAA": 0,
    }


# ===========================================================================
# Utility Helpers
# ===========================================================================


def _fa_country_code(code: str) -> str:
    """Map common country codes to CBDT country code format.

    The CBDT schema uses specific numeric codes, but also accepts
    2-letter ISO codes in some portal versions.
    """
    # Common mappings for Arth users
    # CBDT numeric codes from the ITR-2 schema (CountryCodeExcludingIndia)
    # Format: phone-code-based identifiers from CBDT enum
    code_map = {
        "US": "2", "USA": "2", "UNITED STATES": "2",
        "UK": "44", "GB": "44", "UNITED KINGDOM": "44",
        "SG": "65", "SINGAPORE": "65",
        "AE": "971", "UAE": "971",
        "CA": "1", "CANADA": "1",
        "AU": "61", "AUSTRALIA": "61",
        "DE": "49", "GERMANY": "49",
        "JP": "81", "JAPAN": "81",
        "HK": "852", "HONG KONG": "852",
        "NL": "31", "NETHERLANDS": "31",
        "CH": "41", "SWITZERLAND": "41",
        "IE": "353", "IRELAND": "353",
        "FR": "33", "FRANCE": "33",
    }
    return code_map.get(code.upper().strip(), code) if code else "2"


def _build_bank_details(filing: TaxFiling) -> dict:
    """Bank account details for refund credit."""
    pi = filing.personal_info
    return {
        "BankDtlsFlag": "Y",
        "AddtnlBankDetails": [
            {
                "IFSCCode": pi.bank_ifsc or "SBIN0000001",
                "BankName": pi.bank_name or "State Bank of India",
                "BankAccountNo": pi.bank_account or "00000000001",
                "AccountType": "SB" if pi.bank_type == "savings" else "CA",
                "UseForRefund": "true",
            }
        ]
    }


def _employer_category(filing: TaxFiling) -> str:
    """Determine employer category code per schema enum."""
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


def _state_code(state: str) -> str:
    """Map state name to CBDT state code (2-digit)."""
    state_map = {
        "andhra pradesh": "28", "arunachal pradesh": "12",
        "assam": "18", "bihar": "10", "chhattisgarh": "22",
        "goa": "30", "gujarat": "24", "haryana": "06",
        "himachal pradesh": "02", "jharkhand": "20",
        "karnataka": "29", "kerala": "32", "madhya pradesh": "23",
        "maharashtra": "27", "manipur": "14", "meghalaya": "17",
        "mizoram": "15", "nagaland": "13", "odisha": "21",
        "punjab": "03", "rajasthan": "08", "sikkim": "11",
        "tamil nadu": "33", "telangana": "36", "tripura": "16",
        "uttar pradesh": "09", "uttarakhand": "05",
        "west bengal": "19", "delhi": "07",
        "jammu and kashmir": "01", "ladakh": "37",
        "chandigarh": "04", "puducherry": "34",
        "andaman and nicobar": "35", "dadra and nagar haveli": "26",
        "daman and diu": "25", "lakshadweep": "31",
    }
    return state_map.get(state.lower().strip(), "09") if state else "09"


def _is_gold_stcg(gold_year: str) -> bool:
    """Determine if gold is STCG (held < 2 years from FY 2025-26)."""
    if not gold_year:
        return False
    try:
        purchase_year = int(gold_year.split("-")[0]) if "-" in gold_year else int(gold_year)
        # FY 2025-26: purchase in 2024 or later = STCG
        return purchase_year >= 2024
    except (ValueError, IndexError):
        return False


def _zero_date_range() -> dict:
    """Return a zeroed DateRangeType structure."""
    return {
        "DateRange": {
            "Upto15Of6": 0,
            "Upto15Of9": 0,
            "Up16Of9To15Of12": 0,
            "Up16Of12To15Of3": 0,
            "Up16Of3To31Of3": 0,
        }
    }


# Mapping from common salary component names to CBDT NatureDesc codes
_SALARY_COMPONENT_MAP = {
    "basic": "1", "basic pay": "1", "basic salary": "1",
    "da": "2", "dearness allowance": "2",
    "conveyance": "3", "conveyance allowance": "3", "transport allowance": "3",
    "hra": "4", "house rent allowance": "4",
    "lta": "5", "leave travel allowance": "5", "leave travel concession": "5",
    "children education allowance": "6", "education allowance": "6",
    "other allowance": "7", "special allowance": "7", "meal allowance": "7",
    "telephone": "7", "internet": "7", "medical": "7",
    "nps": "8", "employer nps": "8", "pension contribution": "8",
    "annuity": "11", "pension": "11",
    "gratuity": "13",
    "commission": "14", "fees": "14",
    "advance salary": "15",
    "leave encashment": "16",
    "bonus": "OTH", "incentive": "OTH", "variable pay": "OTH",
    "performance bonus": "OTH", "relocation": "OTH", "joining bonus": "OTH",
}

# Mapping for perquisite component names
_PERQUISITE_COMPONENT_MAP = {
    "accommodation": "1", "housing": "1", "rent free accommodation": "1",
    "car": "2", "vehicle": "2", "automotive": "2",
    "sweeper": "3", "gardener": "3", "watchman": "3", "attendant": "3",
    "gas": "4", "electricity": "4", "water": "4", "utilities": "4",
    "loan": "5", "interest free loan": "5", "concessional loan": "5",
    "holiday": "6", "travel": "7",
    "meals": "8", "food": "8",
    "education": "9",
    "gift": "10", "voucher": "10",
    "credit card": "11",
    "club": "12",
    "movable asset": "13",
    "transfer of asset": "14",
    "other benefit": "15", "amenity": "15",
    "esop": "16", "stock option deferred": "16",
    "rsu": "17", "stock option": "17", "stock": "17", "espp": "17",
    "epf employer excess": "18", "superannuation": "18",
    "pf accretion": "19",
    "esop not deferred": "21",
}


def _build_nature_of_salary(salary) -> dict:
    """Build NatureOfSalary from salary_breakup if available."""
    breakup = salary.salary_breakup
    if not breakup:
        # Fallback: single entry with full salary amount
        if salary.gross_salary > 0:
            return {"OthersIncDtls": [{"NatureDesc": "1", "OthAmount": int(salary.gross_salary)}]}
        return {"OthersIncDtls": []}

    entries = []
    for item in breakup:
        component = (item.get("component") or "").strip().lower()
        amount = int(item.get("amount", 0))
        if amount <= 0:
            continue

        # Check if this is a perquisite (skip — handled separately)
        is_perq = any(k in component for k in ("perquisite", "perq", "esop", "rsu", "stock option"))
        if is_perq:
            continue

        # Map to NatureDesc code
        nature_code = "OTH"
        for keyword, code in _SALARY_COMPONENT_MAP.items():
            if keyword in component:
                nature_code = code
                break

        entry = {"NatureDesc": nature_code, "OthAmount": amount}
        if nature_code == "OTH":
            entry["OthNatOfInc"] = item.get("component", "Other")[:50]
        entries.append(entry)

    if not entries:
        return {"OthersIncDtls": []}
    return {"OthersIncDtls": entries}


def _build_nature_of_perquisites(salary) -> dict:
    """Build NatureOfPerquisites from salary_breakup items tagged as perquisites."""
    breakup = salary.salary_breakup
    entries = []

    if breakup:
        for item in breakup:
            component = (item.get("component") or "").strip().lower()
            amount = int(item.get("amount", 0))
            if amount <= 0:
                continue

            # Only pick perquisite-like items
            is_perq = any(k in component for k in _PERQUISITE_COMPONENT_MAP)
            if not is_perq:
                # Check if explicitly tagged as perquisite
                if "perquisite" not in component and "perq" not in component:
                    continue

            nature_code = "OTH"
            for keyword, code in _PERQUISITE_COMPONENT_MAP.items():
                if keyword in component:
                    nature_code = code
                    break

            entry = {"NatureDesc": nature_code, "OthAmount": amount}
            if nature_code == "OTH":
                entry["OthNatOfInc"] = item.get("component", "Other perquisite")[:50]
            entries.append(entry)

    # If no breakup but perquisites value exists, add a single entry
    if not entries and salary.perquisites > 0:
        entries.append({"NatureDesc": "OTH", "OthNatOfInc": "Perquisites", "OthAmount": int(salary.perquisites)})

    return {"OthersIncDtls": entries}


# TAN prefix → city name (first 3 chars of TAN identify the issuing city)
_TAN_CITY_MAP = {
    "DEL": "New Delhi", "MUM": "Mumbai", "BLR": "Bengaluru", "CHE": "Chennai",
    "HYD": "Hyderabad", "PNE": "Pune", "KOL": "Kolkata", "CAL": "Kolkata",
    "AHM": "Ahmedabad", "JPR": "Jaipur", "LKN": "Lucknow", "CHN": "Chandigarh",
    "PTN": "Patna", "BPL": "Bhopal", "NGP": "Nagpur", "SRT": "Surat",
    "BRD": "Vadodara", "RKT": "Rajkot", "KNP": "Kanpur", "AGR": "Agra",
    "NSK": "Nashik", "AMR": "Amritsar", "JLD": "Jalandhar",
    "CMB": "Coimbatore", "TVD": "Thiruvananthapuram", "MRI": "Madurai",
    "MRT": "Meerut", "SHL": "Shillong", "RCH": "Ranchi",
    "BBN": "Bhubaneswar", "JBP": "Jabalpur", "JDH": "Jodhpur",
    "KLP": "Kolhapur", "VPN": "Visakhapatnam", "PTL": "Patiala",
    "RTK": "Ratnagiri", "ALD": "Allahabad",
}

# TAN prefix → state code (CBDT numeric)
_TAN_STATE_MAP = {
    "DEL": "07", "MUM": "27", "BLR": "29", "CHE": "33", "HYD": "36",
    "PNE": "27", "KOL": "19", "CAL": "19", "AHM": "24", "JPR": "08",
    "LKN": "09", "CHN": "04", "PTN": "10", "BPL": "23", "NGP": "27",
    "SRT": "24", "BRD": "24", "RKT": "24", "KNP": "09", "AGR": "09",
    "NSK": "27", "AMR": "03", "JLD": "03", "CMB": "33", "TVD": "32",
    "MRI": "33", "MRT": "09", "SHL": "17", "RCH": "20", "BBN": "21",
    "JBP": "23", "JDH": "08", "KLP": "27", "VPN": "28", "PTL": "03",
    "RTK": "27", "ALD": "09",
}


def _employer_city_from_tan(tan: str) -> str:
    """Derive employer city from TAN prefix (first 3 chars)."""
    if not tan or len(tan) < 3:
        return " "
    prefix = tan[:3].upper()
    return _TAN_CITY_MAP.get(prefix, " ")


def _state_from_tan(tan: str) -> str:
    """Derive employer state code from TAN prefix."""
    if not tan or len(tan) < 3:
        return "09"  # Default UP (most common)
    prefix = tan[:3].upper()
    return _TAN_STATE_MAP.get(prefix, "09")
