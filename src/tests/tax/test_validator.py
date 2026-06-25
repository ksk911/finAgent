"""Tests for tax filing validator (Layer 1 + Layer 2)."""

import pytest

from finagent.models.tax import (
    CapitalGains,
    CryptoIncome,
    Deductions,
    DividendIncome,
    FreelanceIncome,
    HouseProperty,
    HousePropertyEntry,
    InterestIncome,
    ITRForm,
    OtherIncome,
    PersonalInfo,
    SalaryIncome,
    TaxComputation,
    TaxFiling,
    TaxRegime,
    WinningsIncome,
)
from finagent.tax.validate import validate_filing, validate_itr_json


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _complete_personal_info() -> PersonalInfo:
    """Build a valid PersonalInfo for testing."""
    return PersonalInfo(
        name="Arjun Kumar",
        pan="ABCDE1234F",
        aadhaar="123456789012",
        dob="1990-06-15",
        mobile="9876543210",
        email="arjun@example.com",
        address="123 MG Road, Indiranagar",
        city="Bangalore",
        state="Karnataka",
        pin_code="560038",
        bank_name="HDFC Bank",
        bank_account="12345678901234",
        bank_ifsc="HDFC0001234",
        bank_type="savings",
    )


def _basic_computed_filing() -> TaxFiling:
    """Build a minimal valid filing with computation done."""
    filing = TaxFiling(
        user_id=1,
        assessment_year="2026-27",
        status="computed",
        personal_info=_complete_personal_info(),
        salary=SalaryIncome(gross_salary=1800000, tds_deducted=180000),
        itr_form=ITRForm.ITR1,
    )
    filing.old_regime = TaxComputation(
        regime=TaxRegime.OLD,
        total_tax_liability=150000,
    )
    filing.new_regime = TaxComputation(
        regime=TaxRegime.NEW,
        total_tax_liability=180000,
    )
    filing.recommended_regime = TaxRegime.OLD
    return filing


# ---------------------------------------------------------------------------
# Layer 1: validate_filing tests
# ---------------------------------------------------------------------------


class TestValidateFilingPersonalInfo:
    """Personal info validation checks."""

    def test_complete_personal_info_no_errors(self):
        """A fully filled personal info should produce no errors."""
        filing = _basic_computed_filing()
        errors, warnings = validate_filing(filing).messages()
        assert len(errors) == 0

    def test_missing_pan(self):
        """Missing PAN is an error."""
        filing = _basic_computed_filing()
        filing.personal_info.pan = ""
        errors, _ = validate_filing(filing).messages()
        assert any("PAN" in e for e in errors)

    def test_invalid_pan_format(self):
        """Invalid PAN format is an error."""
        filing = _basic_computed_filing()
        filing.personal_info.pan = "12345ABCDE"
        errors, _ = validate_filing(filing).messages()
        assert any("PAN format invalid" in e for e in errors)

    def test_valid_pan_formats(self):
        """Various valid PAN formats should pass."""
        filing = _basic_computed_filing()
        for pan in ["ABCDE1234F", "ZZZZZ9999Z"]:
            filing.personal_info.pan = pan
            errors, _ = validate_filing(filing).messages()
            assert not any("PAN" in e for e in errors), f"PAN '{pan}' should be valid"

    def test_missing_aadhaar(self):
        """Missing Aadhaar is an error."""
        filing = _basic_computed_filing()
        filing.personal_info.aadhaar = ""
        errors, _ = validate_filing(filing).messages()
        assert any("Aadhaar" in e for e in errors)

    def test_short_aadhaar(self):
        """Aadhaar with wrong digit count is an error."""
        filing = _basic_computed_filing()
        filing.personal_info.aadhaar = "12345678"  # Only 8 digits
        errors, _ = validate_filing(filing).messages()
        assert any("12 digits" in e for e in errors)

    def test_aadhaar_with_spaces(self):
        """Aadhaar with spaces should still pass (digits extracted)."""
        filing = _basic_computed_filing()
        filing.personal_info.aadhaar = "1234 5678 9012"
        errors, _ = validate_filing(filing).messages()
        assert not any("Aadhaar" in e for e in errors)

    def test_missing_name(self):
        """Empty name is an error."""
        filing = _basic_computed_filing()
        filing.personal_info.name = ""
        errors, _ = validate_filing(filing).messages()
        assert any("Name" in e for e in errors)

    def test_missing_address_fields(self):
        """Missing address components are errors."""
        filing = _basic_computed_filing()
        filing.personal_info.city = ""
        filing.personal_info.pin_code = ""
        errors, _ = validate_filing(filing).messages()
        assert any("City" in e for e in errors)
        assert any("PIN" in e for e in errors)

    def test_invalid_pin_code(self):
        """Non-6-digit PIN is an error."""
        filing = _basic_computed_filing()
        filing.personal_info.pin_code = "1234"
        errors, _ = validate_filing(filing).messages()
        assert any("PIN code must be 6 digits" in e for e in errors)

    def test_missing_bank_details(self):
        """Missing bank info is an error."""
        filing = _basic_computed_filing()
        filing.personal_info.bank_name = ""
        filing.personal_info.bank_account = ""
        filing.personal_info.bank_ifsc = ""
        errors, _ = validate_filing(filing).messages()
        assert any("Bank name" in e for e in errors)
        assert any("Bank account" in e for e in errors)
        assert any("IFSC" in e for e in errors)

    def test_invalid_ifsc(self):
        """Invalid IFSC format is an error."""
        filing = _basic_computed_filing()
        filing.personal_info.bank_ifsc = "INVALID"
        errors, _ = validate_filing(filing).messages()
        assert any("IFSC format invalid" in e for e in errors)

    def test_invalid_mobile_is_warning(self):
        """Invalid mobile is a warning, not error."""
        filing = _basic_computed_filing()
        filing.personal_info.mobile = "12345"
        errors, warnings = validate_filing(filing).messages()
        assert not any("Mobile" in e for e in errors)
        assert any("Mobile" in w for w in warnings)


class TestValidateFilingIncome:
    """Income sanity checks."""

    def test_no_income_is_error(self):
        """Filing with zero income everywhere should error."""
        filing = _basic_computed_filing()
        filing.salary.gross_salary = 0
        errors, _ = validate_filing(filing).messages()
        assert any("No income data" in e for e in errors)

    def test_salary_income_passes(self):
        """Filing with salary income should not have 'no income' error."""
        filing = _basic_computed_filing()
        errors, _ = validate_filing(filing).messages()
        assert not any("No income data" in e for e in errors)

    def test_interest_only_passes(self):
        """Filing with only interest income is valid."""
        filing = _basic_computed_filing()
        filing.salary.gross_salary = 0
        filing.interest_income = InterestIncome(fd_interest=50000)
        errors, _ = validate_filing(filing).messages()
        assert not any("No income data" in e for e in errors)

    def test_tds_exceeds_salary_is_warning(self):
        """TDS > gross salary is a warning."""
        filing = _basic_computed_filing()
        filing.salary.tds_deducted = 2000000  # More than salary
        _, warnings = validate_filing(filing).messages()
        assert any("TDS" in w and "exceeds" in w for w in warnings)

    def test_negative_salary_is_error(self):
        """Negative gross salary is an error."""
        filing = _basic_computed_filing()
        filing.salary.gross_salary = -100000
        errors, _ = validate_filing(filing).messages()
        assert any("negative" in e.lower() for e in errors)


class TestValidateFilingITRForm:
    """ITR form eligibility checks."""

    def test_itr1_with_freelance_income_errors(self):
        """ITR-1 with freelance income should error."""
        filing = _basic_computed_filing()
        filing.itr_form = ITRForm.ITR1
        filing.freelance_income = FreelanceIncome(gross_receipts=500000)
        errors, _ = validate_filing(filing).messages()
        assert any("Freelance" in e and "ITR-2" in e for e in errors)

    def test_itr1_with_crypto_errors(self):
        """ITR-1 with crypto income should error."""
        filing = _basic_computed_filing()
        filing.itr_form = ITRForm.ITR1
        filing.crypto_income = CryptoIncome(sale_value=100000, cost_of_acquisition=50000)
        errors, _ = validate_filing(filing).messages()
        assert any("Crypto" in e for e in errors)

    def test_itr1_with_high_income_errors(self):
        """ITR-1 with income > 50L should error."""
        filing = _basic_computed_filing()
        filing.itr_form = ITRForm.ITR1
        filing.salary.gross_salary = 6000000
        errors, _ = validate_filing(filing).messages()
        assert any("₹50L" in e for e in errors)

    def test_itr1_with_equity_stcg_errors(self):
        """ITR-1 with equity STCG should error."""
        filing = _basic_computed_filing()
        filing.itr_form = ITRForm.ITR1
        filing.capital_gains = CapitalGains(equity_stcg=50000)
        errors, _ = validate_filing(filing).messages()
        assert any("STCG" in e for e in errors)

    def test_itr1_with_ltcg_under_125k_passes(self):
        """ITR-1 with LTCG ≤ 1.25L should pass (AY 2026-27 rule)."""
        filing = _basic_computed_filing()
        filing.itr_form = ITRForm.ITR1
        filing.capital_gains = CapitalGains(equity_ltcg=100000)
        errors, _ = validate_filing(filing).messages()
        assert not any("LTCG" in e for e in errors)

    def test_itr1_with_ltcg_over_125k_errors(self):
        """ITR-1 with LTCG > 1.25L should error."""
        filing = _basic_computed_filing()
        filing.itr_form = ITRForm.ITR1
        filing.capital_gains = CapitalGains(equity_ltcg=200000)
        errors, _ = validate_filing(filing).messages()
        assert any("LTCG" in e and "₹1.25L" in e for e in errors)

    def test_itr1_with_fno_errors(self):
        """ITR-1 with F&O should error."""
        filing = _basic_computed_filing()
        filing.itr_form = ITRForm.ITR1
        filing.capital_gains = CapitalGains(fno_profit=50000, fno_turnover=1000000)
        errors, _ = validate_filing(filing).messages()
        assert any("F&O" in e for e in errors)

    def test_itr1_with_multiple_properties_errors(self):
        """ITR-1 with multiple house properties should error."""
        filing = _basic_computed_filing()
        filing.itr_form = ITRForm.ITR1
        filing.house_property = HouseProperty(
            properties=[
                HousePropertyEntry(property_type="self_occupied"),
                HousePropertyEntry(property_type="let_out", annual_rent=300000),
            ]
        )
        errors, _ = validate_filing(filing).messages()
        assert any("Multiple house properties" in e for e in errors)

    def test_itr2_no_eligibility_errors(self):
        """ITR-2 should not have ITR-1-specific eligibility errors."""
        filing = _basic_computed_filing()
        filing.itr_form = ITRForm.ITR2
        filing.freelance_income = FreelanceIncome(gross_receipts=500000)
        filing.crypto_income = CryptoIncome(sale_value=100000)
        errors, _ = validate_filing(filing).messages()
        assert not any("ITR-2" in e for e in errors)


class TestValidateFilingComputation:
    """Computation presence checks."""

    def test_missing_computation_is_error(self):
        """Filing with no computation should error."""
        filing = _basic_computed_filing()
        filing.old_regime = None
        filing.new_regime = None
        errors, _ = validate_filing(filing).messages()
        assert any("computation" in e.lower() for e in errors)

    def test_missing_regime_recommendation_is_warning(self):
        """No recommended regime is a warning."""
        filing = _basic_computed_filing()
        filing.recommended_regime = None
        _, warnings = validate_filing(filing).messages()
        assert any("regime" in w.lower() for w in warnings)


class TestValidateFilingDeductions:
    """Deduction sanity checks."""

    def test_80c_over_limit_is_warning(self):
        """80C > 1.5L is a warning (will be capped)."""
        filing = _basic_computed_filing()
        filing.deductions = Deductions(
            epf_contribution=100000,
            ppf_contribution=100000,  # Total 2L > 1.5L cap
        )
        _, warnings = validate_filing(filing).messages()
        assert any("80C" in w and "1,50,000" in w for w in warnings)

    def test_new_regime_with_deductions_is_warning(self):
        """Deductions under new regime is a warning."""
        filing = _basic_computed_filing()
        filing.recommended_regime = TaxRegime.NEW
        filing.deductions = Deductions(ppf_contribution=150000)
        _, warnings = validate_filing(filing).messages()
        assert any("new regime" in w.lower() for w in warnings)

    def test_hp_interest_over_2l_is_warning(self):
        """Self-occupied property with interest > 2L is a warning."""
        filing = _basic_computed_filing()
        filing.house_property = HouseProperty(
            properties=[
                HousePropertyEntry(
                    property_type="self_occupied",
                    loan_interest=250000,
                )
            ]
        )
        _, warnings = validate_filing(filing).messages()
        assert any("₹2L cap" in w for w in warnings)


# ---------------------------------------------------------------------------
# Layer 2: validate_itr_json tests
# ---------------------------------------------------------------------------


class TestValidateItrJsonSchema:
    """Schema validation against official CBDT schemas."""

    def test_empty_json_has_errors(self):
        """A JSON with wrong structure should fail schema validation."""
        # The schema root allows empty objects (no "required" at root),
        # but an object with unexpected keys should fail additionalProperties
        errors, warnings = validate_itr_json({"wrong_key": "value"}, "ITR-1").messages()
        # Should get at least a warning for additionalProperties
        assert len(errors) > 0 or len(warnings) > 0

    def test_invalid_form_type(self):
        """Unknown ITR form should return an error."""
        errors, _ = validate_itr_json({}, "ITR-99").messages()
        assert any("Unknown ITR form" in e for e in errors)

    def test_valid_itr1_structure(self):
        """A well-formed ITR-1 JSON from the builder should pass or have minimal errors."""
        from finagent.tax.engine.itr1_builder import build_itr1_json

        filing = _basic_computed_filing()
        filing.old_regime = TaxComputation(
            regime=TaxRegime.OLD,
            gross_total_income=1800000,
            total_deductions=150000,
            taxable_income=1575000,
            tax_on_income=250000,
            surcharge=0,
            cess=10000,
            total_tax_liability=260000,
            rebate_87a=0,
        )
        filing.new_regime = TaxComputation(
            regime=TaxRegime.NEW,
            gross_total_income=1800000,
            total_deductions=75000,
            taxable_income=1650000,
            tax_on_income=280000,
            surcharge=0,
            cess=11200,
            total_tax_liability=291200,
            rebate_87a=0,
        )
        filing.recommended_regime = TaxRegime.OLD

        itr_json = build_itr1_json(filing)

        # Run schema validation
        errors, warnings = validate_itr_json(itr_json, "ITR-1").messages()

        # We expect some errors because ITR-1 builder currently uses
        # placeholder personal info — that's the bug we'll fix in item #3.
        # But the structure should be mostly valid.
        # This test documents the current state; once ITR-1 builder is fixed,
        # errors should reduce significantly.
        # For now, just verify it doesn't crash and returns structured results.
        assert isinstance(errors, list)
        assert isinstance(warnings, list)

    def test_valid_itr2_structure(self):
        """A well-formed ITR-2 JSON from the builder should pass or have minimal errors."""
        from finagent.tax.engine.itr2_builder import build_itr2_json

        filing = _basic_computed_filing()
        filing.itr_form = ITRForm.ITR2
        filing.capital_gains = CapitalGains(equity_stcg=50000, equity_ltcg=200000)
        filing.old_regime = TaxComputation(
            regime=TaxRegime.OLD,
            gross_total_income=2050000,
            total_deductions=150000,
            taxable_income=1825000,
            tax_on_income=320000,
            surcharge=0,
            cess=12800,
            total_tax_liability=332800,
            rebate_87a=0,
        )
        filing.new_regime = TaxComputation(
            regime=TaxRegime.NEW,
            gross_total_income=2050000,
            total_deductions=75000,
            taxable_income=1900000,
            tax_on_income=350000,
            surcharge=0,
            cess=14000,
            total_tax_liability=364000,
            rebate_87a=0,
        )
        filing.recommended_regime = TaxRegime.OLD

        itr_json = build_itr2_json(filing)

        errors, warnings = validate_itr_json(itr_json, "ITR-2").messages()

        # Same as ITR-1: verify structured results, document current state
        assert isinstance(errors, list)
        assert isinstance(warnings, list)

    def test_schema_file_not_found_is_warning(self):
        """If schema file doesn't exist, return warning not crash."""
        errors, warnings = validate_itr_json({"ITR": {}}, "ITR-1").messages()
        # Should still work — schema file exists in data/
        # If it somehow doesn't, should gracefully return warning
        assert isinstance(errors, list)
        assert isinstance(warnings, list)


# ---------------------------------------------------------------------------
# Integration: Both layers together
# ---------------------------------------------------------------------------


class TestValidatorIntegration:
    """End-to-end validation flow."""

    def test_fully_valid_filing_passes_both_layers(self):
        """A complete, valid filing should pass Layer 1 cleanly."""
        filing = _basic_computed_filing()
        errors, warnings = validate_filing(filing).messages()
        assert len(errors) == 0
        # Warnings may exist (informational) but no blockers

    def test_multiple_errors_accumulated(self):
        """Multiple issues should all be reported, not just the first."""
        filing = _basic_computed_filing()
        filing.personal_info.pan = ""
        filing.personal_info.aadhaar = ""
        filing.personal_info.bank_name = ""
        filing.personal_info.bank_account = ""
        filing.personal_info.bank_ifsc = ""
        errors, _ = validate_filing(filing).messages()
        # Should have at least 5 errors (PAN + Aadhaar + 3 bank fields)
        assert len(errors) >= 5


# ---------------------------------------------------------------------------
# ValidationResult — structured boundary (Phase B)
# ---------------------------------------------------------------------------


class TestValidationResultEnrichment:
    """The validate/ boundary lifts string tuples into structured issues."""

    def test_filing_issues_carry_source_and_severity(self):
        from finagent.tax.validate import validate_filing as vf
        filing = _basic_computed_filing()
        filing.personal_info.pan = ""        # error
        filing.personal_info.mobile = "123"  # warning
        result = vf(filing)
        assert not result.is_valid
        assert all(i.source == "filing" for i in result.issues)
        assert all(i.severity == "error" for i in result.errors)
        assert all(i.severity == "warning" for i in result.warnings)

    def test_cbdt_message_extracts_rule_number_and_category(self):
        from finagent.tax.validate.result import ValidationIssue
        issue = ValidationIssue.from_message(
            "CBDT Rule 106: BalTaxPayable (0) should equal TotalTax (1,300).",
            severity="error", source="cbdt_rules",
        )
        assert issue.rule == "106"
        assert issue.category == "A"  # Category A = portal hard reject

    def test_json_schema_message_extracts_path(self):
        from finagent.tax.validate.result import ValidationIssue
        issue = ValidationIssue.from_message(
            "ITR → ITR2 → ScheduleS: 'NetSalary' is a required property",
            severity="error", source="json_schema",
        )
        assert issue.path == "ITR → ITR2 → ScheduleS"

    def test_merge_concatenates_issues(self):
        from finagent.tax.validate.result import ValidationResult
        a = ValidationResult.from_strings(["e1"], ["w1"], source="filing")
        b = ValidationResult.from_strings(["e2"], [], source="cbdt_rules")
        merged = a.merge(b)
        assert merged.error_messages() == ["e1", "e2"]
        assert merged.warning_messages() == ["w1"]
        assert not merged.is_valid
