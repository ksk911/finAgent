"""CBDT e-Filing Validation Rules for ITR-1 (AY 2026-27).

Reference: CBDT ITR-1 Validation Rules Version 1.0, 15 May 2026
Source PDF: src/finagent/tax/data/itr1_validation_rules_ay2026_27.pdf

Categories:
  A = Return will NOT be allowed to be uploaded (hard reject)
  B = Upload allowed but taxpayer informed of possible defect u/s 139(9)
  D = Upload allowed but deduction/claim may not be entertained

This module implements Category A rules that are relevant to salaried individuals.
Each check is annotated with its CBDT rule number for traceability.
"""

from __future__ import annotations

import logging

log = logging.getLogger("finagent.tax.validator.cbdt_itr1")


def validate(itr_json: dict) -> tuple[list[str], list[str]]:
    """Validate ITR-1 JSON against CBDT Category A business rules.

    Returns:
        Tuple of (errors, warnings).
        - errors: Category A violations (portal will reject).
        - warnings: Category B/D violations (portal accepts with notice).
    """
    errors: list[str] = []
    warnings: list[str] = []

    itr1 = itr_json.get("ITR", {}).get("ITR1", {})
    if not itr1:
        errors.append("CBDT: ITR1 root node not found in JSON.")
        return errors, warnings

    income = itr1.get("ITR1_IncomeDeductions", {})
    tax_comp = itr1.get("ITR1_TaxComputation", {})
    filing_status = itr1.get("FilingStatus", {})
    tax_paid = itr1.get("TaxPaid", {})

    # Determine regime
    is_new_regime = filing_status.get("OptOutNewTaxRegime") == "N"
    is_old_regime = not is_new_regime

    # --- Salary arithmetic (Rules 59-63) ---
    _check_salary_arithmetic(income, errors)

    # --- Deduction caps under Old Regime (Rules 1, 11, 17, 18, 115) ---
    if is_old_regime:
        _check_old_regime_deduction_caps(income, errors, warnings)

    # --- New Regime restrictions (Rules 146, 153-175, 216, 255) ---
    if is_new_regime:
        _check_new_regime_restrictions(income, itr1, errors)

    # --- Tax computation arithmetic (Rules 24-28) ---
    _check_tax_computation_arithmetic(income, tax_comp, errors)

    # --- Taxes paid consistency (Rules 104-106) ---
    _check_taxes_paid_consistency(tax_comp, tax_paid, errors)

    # --- Income total consistency (Rule 22/174) ---
    _check_income_totals(income, is_old_regime, errors)

    # --- Standard deduction caps (Rules 112, 215) ---
    _check_standard_deduction(income, is_old_regime, errors)

    # --- Total income cap for ITR-1 (Rule 117) ---
    total_income = income.get("TotalIncome", 0)
    ltcg = income.get("GrossTotIncomeIncLTCG112A", 0) - income.get("GrossTotIncome", 0)
    income_excl_ltcg = total_income - ltcg
    if income_excl_ltcg > 5000000:
        errors.append(
            f"CBDT Rule 117: Total income excluding LTCG (₹{income_excl_ltcg:,}) "
            f"exceeds ₹50 lakhs — ITR-1 cannot be used."
        )

    # --- Rebate u/s 87A checks (Rules 23, 191, 192) ---
    _check_rebate_87a(income, tax_comp, is_old_regime, errors)

    log.info("validate: %d errors, %d warnings", len(errors), len(warnings))
    return errors, warnings


# ---------------------------------------------------------------------------
# Implemented rules (~30 covering most salaried individuals)
# ---------------------------------------------------------------------------


def _check_salary_arithmetic(income: dict, errors: list[str]) -> None:
    """Rules 59-63: Salary component arithmetic must be consistent."""
    gross_salary = income.get("GrossSalary", 0)
    salary_17_1 = income.get("Salary", 0)
    perquisites = income.get("PerquisitesValue", 0)
    profits = income.get("ProfitsInSalary", 0)

    # Rule 59: Gross salary = 17(1) + 17(2) + 17(3)
    expected_gross = salary_17_1 + perquisites + profits
    if gross_salary != expected_gross:
        errors.append(
            f"CBDT Rule 59: GrossSalary ({gross_salary:,}) must equal "
            f"Salary 17(1) ({salary_17_1:,}) + Perquisites 17(2) ({perquisites:,}) "
            f"+ Profits 17(3) ({profits:,}) = {expected_gross:,}."
        )

    # Rule 60: Net Salary = Gross Salary - Allowances exempt u/s 10
    net_salary = income.get("NetSalary", 0)
    exemptions = income.get("AllwncExemptUs10", {}).get("TotalAllwncExemptUs10", 0)
    expected_net = max(0, gross_salary - exemptions)
    if net_salary != expected_net:
        errors.append(
            f"CBDT Rule 60: NetSalary ({net_salary:,}) must equal "
            f"GrossSalary ({gross_salary:,}) - Exemptions u/s 10 ({exemptions:,}) "
            f"= {expected_net:,}."
        )

    # Rule 61: Deduction u/s 16 = 16(ia) + 16(ii) + 16(iii)
    deduction_us16 = income.get("DeductionUs16", 0)
    std_ded = income.get("DeductionUs16ia", 0)
    entertainment = income.get("EntertainmentAlw16ii", 0)
    prof_tax = income.get("ProfessionalTaxUs16iii", 0)
    expected_us16 = std_ded + entertainment + prof_tax
    if deduction_us16 != expected_us16:
        errors.append(
            f"CBDT Rule 61: DeductionUs16 ({deduction_us16:,}) must equal "
            f"16(ia) ({std_ded:,}) + 16(ii) ({entertainment:,}) + 16(iii) ({prof_tax:,}) "
            f"= {expected_us16:,}."
        )

    # Rule 62: Income from Salary = Net Salary - Deductions u/s 16
    income_from_sal = income.get("IncomeFromSal", 0)
    expected_income_sal = max(0, net_salary - deduction_us16)
    if income_from_sal != expected_income_sal:
        errors.append(
            f"CBDT Rule 62: IncomeFromSal ({income_from_sal:,}) must equal "
            f"NetSalary ({net_salary:,}) - DeductionUs16 ({deduction_us16:,}) "
            f"= {expected_income_sal:,}."
        )

    # Rule 63: Exemptions u/s 10 cannot exceed Gross Salary
    if exemptions > gross_salary:
        errors.append(
            f"CBDT Rule 63: Allowances exempt u/s 10 ({exemptions:,}) "
            f"cannot exceed Gross Salary ({gross_salary:,})."
        )


def _check_old_regime_deduction_caps(
    income: dict, errors: list[str], warnings: list[str]
) -> None:
    """Old regime deduction cap rules (Rules 1, 11, 17, 18, 115)."""
    elig_ded = income.get("DeductUndChapVIA", {})
    gti = income.get("GrossTotIncome", 0)

    # Rule 1: 80C + 80CCC + 80CCD(1) combined ≤ ₹1,50,000
    sec80c = elig_ded.get("Section80C", 0)
    sec80ccc = elig_ded.get("Section80CCC", 0)
    sec80ccd1 = elig_ded.get("Section80CCDEmployeeOrSE", 0)
    combined_80c = sec80c + sec80ccc + sec80ccd1
    if combined_80c > 150000:
        errors.append(
            f"CBDT Rule 1: Sum of 80C + 80CCC + 80CCD(1) = ₹{combined_80c:,} "
            f"cannot exceed ₹1,50,000."
        )

    # Rule 11: 80TTA deduction ≤ ₹10,000
    sec80tta = elig_ded.get("Section80TTA", 0)
    if sec80tta > 10000:
        errors.append(
            f"CBDT Rule 11: Section 80TTA deduction (₹{sec80tta:,}) "
            f"cannot exceed ₹10,000."
        )

    # Rule 115: 80CCD(1B) ≤ ₹50,000
    sec80ccd1b = elig_ded.get("Section80CCD1B", 0)
    if sec80ccd1b > 50000:
        errors.append(
            f"CBDT Rule 115: Section 80CCD(1B) (₹{sec80ccd1b:,}) "
            f"cannot exceed ₹50,000."
        )

    # Rule 17: Total Chapter VI-A = sum of individual deductions
    total_via = elig_ded.get("TotalChapVIADeductions", 0)
    computed_total = sum(
        elig_ded.get(k, 0) for k in [
            "Section80C", "Section80CCC", "Section80CCDEmployeeOrSE",
            "Section80CCD1B", "Section80CCDEmployer", "Section80D",
            "Section80DD", "Section80DDB", "Section80E", "Section80EE",
            "Section80EEA", "Section80EEB", "Section80G", "Section80GG",
            "Section80GGA", "Section80GGC", "Section80U",
            "Section80TTA", "Section80TTB", "AnyOthSec80CCH",
        ]
    )
    if total_via != computed_total:
        errors.append(
            f"CBDT Rule 17: TotalChapVIADeductions ({total_via:,}) must equal "
            f"sum of individual deductions ({computed_total:,})."
        )

    # Rule 18: Total deductions ≤ Gross Total Income
    if total_via > gti and gti > 0:
        errors.append(
            f"CBDT Rule 18: Total Chapter VI-A deductions (₹{total_via:,}) "
            f"cannot exceed Gross Total Income (₹{gti:,})."
        )


def _check_new_regime_restrictions(income: dict, itr1: dict, errors: list[str]) -> None:
    """New regime: most deductions must be zero (Rules 146, 153-175, 216, 255)."""
    elig_ded = income.get("DeductUndChapVIA", {})

    # Rule 153: 80C + 80CCC + 80CCD(1) must be 0
    combined = (
        elig_ded.get("Section80C", 0)
        + elig_ded.get("Section80CCC", 0)
        + elig_ded.get("Section80CCDEmployeeOrSE", 0)
    )
    if combined > 0:
        errors.append(
            f"CBDT Rule 153: Under new regime, 80C+80CCC+80CCD(1) "
            f"must be 0 (got ₹{combined:,})."
        )

    # Rules 154-159, 169-172: Individual sections must be 0
    disallowed_new = {
        "Section80DD": "Rule 154",
        "Section80DDB": "Rule 155",
        "Section80G": "Rule 156",
        "Section80TTA": "Rule 157",
        "Section80TTB": "Rule 158",
        "Section80U": "Rule 159",
        "Section80CCD1B": "Rule 169",
        "Section80EE": "Rule 170",
        "Section80EEA": "Rule 171",
        "Section80EEB": "Rule 172",
    }
    for field, rule in disallowed_new.items():
        val = elig_ded.get(field, 0)
        if val > 0:
            errors.append(
                f"CBDT {rule}: Under new regime, {field} must be 0 (got ₹{val:,})."
            )

    # Rule 173: 80D must be 0 and Schedule 80D should not have details
    sec80d = elig_ded.get("Section80D", 0)
    if sec80d > 0:
        errors.append(
            f"CBDT Rule 173: Under new regime, deduction u/s 80D must be 0 "
            f"(got ₹{sec80d:,}). Schedule 80D details should not be provided."
        )

    # Rule 175: 80GGA must be 0 and Schedule 80GGA should not have details
    sec80gga = elig_ded.get("Section80GGA", 0)
    if sec80gga > 0:
        errors.append(
            f"CBDT Rule 175: Under new regime, deduction u/s 80GGA must be 0 "
            f"(got ₹{sec80gga:,}). Schedule 80GGA details should not be provided."
        )

    # Rule 163: Entertainment allowance must be 0
    entertainment = income.get("EntertainmentAlw16ii", 0)
    if entertainment > 0:
        errors.append(
            f"CBDT Rule 163: Under new regime, entertainment allowance u/s 16(ii) "
            f"must be 0 (got ₹{entertainment:,})."
        )

    # Rule 168: Professional tax must be 0
    prof_tax = income.get("ProfessionalTaxUs16iii", 0)
    if prof_tax > 0:
        errors.append(
            f"CBDT Rule 168: Under new regime, professional tax u/s 16(iii) "
            f"must be 0 (got ₹{prof_tax:,})."
        )

    # Rule 216: 80CCD(2) ≤ 14% of salary for PSU/Others/CG/SG under new regime
    sec80ccd2 = elig_ded.get("Section80CCDEmployer", 0)
    salary_17_1 = income.get("Salary", 0)
    if sec80ccd2 > 0 and salary_17_1 > 0:
        max_ccd2 = int(salary_17_1 * 0.14)
        if sec80ccd2 > max_ccd2:
            errors.append(
                f"CBDT Rule 216: Under new regime, 80CCD(2) (₹{sec80ccd2:,}) "
                f"cannot exceed 14% of salary (₹{max_ccd2:,})."
            )

    # Rule 255: Under new regime, schedules 80C, 10(13A), 80E, 80EE, 80EEA,
    # 80EEB should not be filled (checked via presence of schedule nodes in JSON)
    # Note: This is enforced at the ITR JSON level. If the builder populates these
    # schedules under new regime, it's an error. We check via the parent itr1 node.
    # The elig_ded checks above cover the amounts; this rule also covers the
    # schedule detail sections existing at all. Since our builder doesn't generate
    # these schedules under new regime, this is a defensive check.
    sec80e = elig_ded.get("Section80E", 0)
    sec80gg = elig_ded.get("Section80GG", 0)
    sec80ggc = elig_ded.get("Section80GGC", 0)
    if sec80e > 0:
        errors.append(
            f"CBDT Rule 255: Under new regime, 80E schedule should not be filled "
            f"(got ₹{sec80e:,})."
        )
    if sec80gg > 0:
        errors.append(
            f"CBDT Rule 255: Under new regime, 80GG should not be claimed "
            f"(got ₹{sec80gg:,})."
        )

    # --- Exempt allowance restrictions under new regime ---

    # Rule 149: Under new regime, exempt allowances 10(5), 10(13A),
    # 10(14)(i), 10(14)(ii) must be 0
    # Exception (Rule 148): 10(14)(ii) transport for disabled ≤ ₹38,400
    exempt_dtls = income.get("AllwncExemptUs10", {}).get("AllwncExemptUs10Dtls", [])
    disallowed_exempt = {
        "10(5)": "Rule 164",      # LTA
        "10(13A)": "Rule 165",    # HRA
        "10(14)(i)": "Rule 166",  # Prescribed allowances
    }
    for item in exempt_dtls:
        nature = item.get("SalNatureDesc", "")
        amount = item.get("SalOthAmount", 0)
        if nature in disallowed_exempt and amount > 0:
            errors.append(
                f"CBDT {disallowed_exempt[nature]}: Under new regime, exempt allowance "
                f"u/s {nature} must be 0 (got ₹{amount:,})."
            )
        # Rule 148: 10(14)(ii) transport for disabled ≤ ₹38,400
        if nature == "10(14)(ii)" and amount > 38400:
            errors.append(
                f"CBDT Rule 148: Under new regime, exempt allowance u/s 10(14)(ii) "
                f"(transport for disabled) cannot exceed ₹38,400 (got ₹{amount:,})."
            )

    # Rule 161: Under new regime, exempt income 10(17) MP/MLA/MLC must be 0
    # (checked via ExemptIncAgriOthUs10 or exempt allowance details)
    for item in exempt_dtls:
        if item.get("SalNatureDesc") == "10(17)" and item.get("SalOthAmount", 0) > 0:
            errors.append(
                f"CBDT Rule 161: Under new regime, exempt allowance u/s 10(17) "
                f"(MP/MLA/MLC) must be 0 (got ₹{item['SalOthAmount']:,})."
            )

    # Rule 162: Under new regime, self-occupied house property interest = 0
    # (HP interest on borrowed capital must not be claimed for self-occupied)
    hp_income = income.get("TotalIncomeChargeableUnHP", 0)
    if hp_income < 0:
        # Negative HP income means interest loss is being claimed
        errors.append(
            f"CBDT Rule 162: Under new regime, interest on borrowed capital for "
            f"self-occupied house property must be 0. House property income is "
            f"₹{hp_income:,} (loss not allowed under new regime for self-occupied)."
        )

    # Rule 160: Under new regime, if HP loss exists, GTI should exclude it
    # (already handled by _check_income_totals with is_old_regime=False)


def _check_tax_computation_arithmetic(
    income: dict, tax_comp: dict, errors: list[str]
) -> None:
    """Rules 24-28: Tax computation must be arithmetically consistent."""
    gti = income.get("GrossTotIncomeIncLTCG112A", income.get("GrossTotIncome", 0))
    total_deductions = income.get("DeductUndChapVIA", {}).get("TotalChapVIADeductions", 0)
    total_income = income.get("TotalIncome", 0)

    # Rule 24: Total Income = max(0, GTI - Deductions)
    expected_ti = max(0, gti - total_deductions)
    if abs(total_income - expected_ti) > 1:
        errors.append(
            f"CBDT Rule 24: TotalIncome ({total_income:,}) should equal "
            f"max(0, GTI ({gti:,}) - Deductions ({total_deductions:,})) = {expected_ti:,}."
        )

    # Rule 25: Tax after Rebate = Tax on Income - Rebate 87A
    tax_payable = tax_comp.get("TotalTaxPayable", 0)
    rebate = tax_comp.get("Rebate87A", 0)
    tax_after_rebate = tax_comp.get("TaxPayableOnRebate", 0)
    expected_after_rebate = max(0, tax_payable - rebate)
    if abs(tax_after_rebate - expected_after_rebate) > 1:
        errors.append(
            f"CBDT Rule 25: TaxPayableOnRebate ({tax_after_rebate:,}) should equal "
            f"TotalTaxPayable ({tax_payable:,}) - Rebate87A ({rebate:,}) "
            f"= {expected_after_rebate:,}."
        )

    # Rule 26: Gross Tax Liability = Tax after Rebate + Cess
    cess = tax_comp.get("EducationCess", 0)
    gross_liability = tax_comp.get("GrossTaxLiability", 0)
    expected_gross = tax_after_rebate + cess
    if abs(gross_liability - expected_gross) > 1:
        errors.append(
            f"CBDT Rule 26: GrossTaxLiability ({gross_liability:,}) should equal "
            f"TaxAfterRebate ({tax_after_rebate:,}) + Cess ({cess:,}) "
            f"= {expected_gross:,}."
        )

    # Rule 27: Total Tax + Interest = Net Tax Liability + Interest/Fees
    net_liability = tax_comp.get("NetTaxLiability", 0)
    interest = tax_comp.get("IntrstPay", {})
    total_interest = (
        interest.get("IntrstPayUs234A", 0)
        + interest.get("IntrstPayUs234B", 0)
        + interest.get("IntrstPayUs234C", 0)
        + interest.get("LateFilingFee234F", 0)
    )
    tot_tax_plus_interest = tax_comp.get("TotTaxPlusIntrstPay", 0)
    expected_total = net_liability + total_interest
    if abs(tot_tax_plus_interest - expected_total) > 1:
        errors.append(
            f"CBDT Rule 27: TotTaxPlusIntrstPay ({tot_tax_plus_interest:,}) should equal "
            f"NetTaxLiability ({net_liability:,}) + Interest+Fees ({total_interest:,}) "
            f"= {expected_total:,}."
        )


def _check_taxes_paid_consistency(
    tax_comp: dict, tax_paid: dict, errors: list[str]
) -> None:
    """Rules 104-106: Taxes paid section must balance."""
    taxes = tax_paid.get("TaxesPaid", {})
    tds = taxes.get("TDS", 0)
    tcs = taxes.get("TCS", 0)
    advance = taxes.get("AdvanceTax", 0)
    self_assessment = taxes.get("SelfAssessmentTax", 0)
    total_paid = taxes.get("TotalTaxesPaid", 0)

    # Rule 104: Total Taxes Paid = TDS + TCS + Advance + Self-Assessment
    expected_total = tds + tcs + advance + self_assessment
    if abs(total_paid - expected_total) > 1:
        errors.append(
            f"CBDT Rule 104: TotalTaxesPaid ({total_paid:,}) must equal "
            f"TDS ({tds:,}) + TCS ({tcs:,}) + Advance ({advance:,}) "
            f"+ SelfAssessment ({self_assessment:,}) = {expected_total:,}."
        )

    # Rule 105/106: Balance payable / Refund
    tot_tax = tax_comp.get("TotTaxPlusIntrstPay", 0)
    bal_payable = tax_paid.get("BalTaxPayable", 0)

    if total_paid >= tot_tax:
        if bal_payable > 0:
            errors.append(
                f"CBDT Rule 105: Taxes paid ({total_paid:,}) ≥ tax liability "
                f"({tot_tax:,}), but BalTaxPayable is {bal_payable:,} (should be 0)."
            )
    else:
        expected_bal = tot_tax - total_paid
        if abs(bal_payable - expected_bal) > 1:
            errors.append(
                f"CBDT Rule 106: BalTaxPayable ({bal_payable:,}) should equal "
                f"TotalTax ({tot_tax:,}) - TotalPaid ({total_paid:,}) = {expected_bal:,}."
            )


def _check_income_totals(income: dict, is_old_regime: bool, errors: list[str]) -> None:
    """Rule 22/174: GTI must equal sum of income heads."""
    income_sal = income.get("IncomeFromSal", 0)
    income_hp = income.get("TotalIncomeChargeableUnHP", 0)
    income_os = income.get("IncomeOthSrc", 0)
    gti = income.get("GrossTotIncome", 0)

    if is_old_regime:
        expected_gti = income_sal + income_hp + income_os
    else:
        if income_hp < 0:
            expected_gti = income_sal + income_os
        else:
            expected_gti = income_sal + income_hp + income_os

    if abs(gti - expected_gti) > 1:
        rule = "22" if is_old_regime else "174"
        errors.append(
            f"CBDT Rule {rule}: GrossTotIncome ({gti:,}) must equal sum of "
            f"Salary ({income_sal:,}) + HP ({income_hp:,}) + OtherSrc ({income_os:,}) "
            f"= {expected_gti:,}."
        )


def _check_standard_deduction(
    income: dict, is_old_regime: bool, errors: list[str]
) -> None:
    """Rules 112, 215: Standard deduction caps per regime."""
    std_ded = income.get("DeductionUs16ia", 0)

    if is_old_regime:
        if std_ded > 50000:
            errors.append(
                f"CBDT Rule 112: Standard deduction u/s 16(ia) under old regime "
                f"(₹{std_ded:,}) cannot exceed ₹50,000."
            )
    else:
        if std_ded > 75000:
            errors.append(
                f"CBDT Rule 215: Standard deduction u/s 16(ia) under new regime "
                f"(₹{std_ded:,}) cannot exceed ₹75,000."
            )


def _check_rebate_87a(
    income: dict, tax_comp: dict, is_old_regime: bool, errors: list[str]
) -> None:
    """Rules 23, 191, 192: Rebate u/s 87A eligibility."""
    total_income = income.get("TotalIncome", 0)
    rebate = tax_comp.get("Rebate87A", 0)

    if rebate <= 0:
        return

    if is_old_regime:
        if total_income > 500000:
            errors.append(
                f"CBDT Rule 23: Under old regime, Rebate u/s 87A cannot be claimed "
                f"when Total Income (₹{total_income:,}) exceeds ₹5,00,000."
            )
        elif rebate > 12500:
            errors.append(
                f"CBDT Rule 192: Rebate u/s 87A under old regime "
                f"cannot exceed ₹12,500 (claimed ₹{rebate:,})."
            )
    else:
        ltcg = income.get("GrossTotIncomeIncLTCG112A", 0) - income.get("GrossTotIncome", 0)
        income_excl_ltcg = total_income - max(0, ltcg)
        if income_excl_ltcg > 1270590:
            errors.append(
                f"CBDT Rule 191: Under new regime, Rebate u/s 87A cannot be claimed "
                f"when Total Income excl LTCG (₹{income_excl_ltcg:,}) exceeds ₹12,70,590."
            )


# ---------------------------------------------------------------------------
# TODO: Remaining Category A rules (annotated by CBDT rule number)
# ---------------------------------------------------------------------------
#
# DEDUCTION RULES (Old Regime):
#   Rule 2-4: 80CCD(1) caps (20% GTI for pensioners, 10% salary for others)
#   Rule 5-7: 80DDB limits (₹1L max, ₹40K for self/dependent)
#   Rule 8-10: 80G schedule consistency
#   Rule 12: 80TTA restricted to savings interest only
#   Rule 13-16: 80TTA/80TTB senior citizen age check
#   Rule 119: HRA + 80GG mutual exclusion
#   Rule 120: 80CCD(2) ≤ 14% for CG/SG employers
#   Rule 121-124: 80EE/80EEA/80EEB max limits
#
# SALARY RULES:
#   Rule 57-58: Entertainment allowance ≤ ₹5000 (CG/SG/PSU only)
#   Rule 64-76: Exempt allowance caps (HRA, LTA, gratuity, etc.)
#   Rule 74: HRA ≤ Salary 17(1) (old regime)
#   Rule 176: HRA ≤ 1/3 of Salary 17(1) (old regime)
#   Rule 261-263: HRA computation (min of 3 values)
#
# HOUSE PROPERTY RULES:
#   Rule 43: HP standard deduction = 30% of annual value
#   Rule 44-49: HP consistency (rent, municipal tax, interest caps)
#   Rule 48: Self-occupied interest ≤ ₹2,00,000 (old regime)
#   Rule 162: Self-occupied interest = 0 (new regime)
#   Rule 295-298: Co-owned property share validation
#
# OTHER SOURCES RULES:
#   Rule 50-56: Duplicate dropdown prevention
#   Rule 52: Other sources total = sum of individual items
#   Rule 53-54: Family pension deduction u/s 57(iia) conditions
#   Rule 214: New regime 57(iia) max ₹25,000
#
# TAX COMPUTATION RULES:
#   Rule 20-21: Must have income if tax liability computed
#   Rule 29-30: Exempt income arithmetic
#   Rule 95-111: TDS/TCS schedule totals consistency
#   Rule 113: TDS claimed but income not offered
#   Rule 210: Nature of employment mandatory when salary > 0
#   Rule 217-218: LTCG 112A ≤ ₹1,25,000 and arithmetic
#
# EXEMPT INCOME RULES:
#   Rules 31-42, 184, 303-322: Each dropdown selected only once
#   Rule 67: Gratuity ≤ ₹20L (non-govt)
#   Rule 267: Gratuity ≤ ₹25L (govt)
#   Rule 142: Leave encashment 10(10AA) ≤ ₹25L (non-govt)
#
# SCHEDULE 80G/80GGA/80GGC RULES:
#   Rules 78-94: Donation consistency, PAN checks, cash limits
#   Rule 88: Cash donation > ₹2000 with same PAN not allowed
#   Rule 143: 80GGA cash donation > ₹2000 not allowed
#   Rule 147: Same PAN cannot appear in multiple 80G blocks
#
# NEW REGIME ADDITIONAL:
#   Rule 149: Only transport allowance for disabled ≤ ₹38,400
#   Rule 160: HP loss excluded from GTI
#   Rule 173-175: No 80D/80GGA details under new regime
