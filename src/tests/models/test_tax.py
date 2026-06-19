"""Unit tests for tax data models.

Validates: Requirements 7.1, 7.2
"""

import pytest

from finagent.models.tax import (
    CapitalGains,
    Deductions,
    ITRForm,
    SalaryIncome,
    TaxComputation,
    TaxFiling,
    TaxRegime,
)


# --- Basic model instantiation ---


class TestEnums:
    def test_tax_regime_values(self):
        assert TaxRegime.OLD.value == "old"
        assert TaxRegime.NEW.value == "new"

    def test_itr_form_values(self):
        assert ITRForm.ITR1.value == "ITR-1"
        assert ITRForm.ITR2.value == "ITR-2"


class TestTaxFilingDefaults:
    def test_default_assessment_year(self):
        filing = TaxFiling()
        assert filing.assessment_year == "2026-27"
        assert filing.financial_year == "2025-26"

    def test_default_status_and_form(self):
        filing = TaxFiling()
        assert filing.status == "draft"
        assert filing.itr_form == ITRForm.ITR1

    def test_default_income_sources(self):
        filing = TaxFiling()
        assert filing.salary.gross_salary == 0
        assert filing.capital_gains.equity_stcg == 0
        assert filing.other_income.savings_interest == 0

    def test_default_computation_results(self):
        filing = TaxFiling()
        assert filing.old_regime is None
        assert filing.new_regime is None
        assert filing.recommended_regime is None
        assert filing.savings_from_recommendation == 0

    def test_default_validation(self):
        filing = TaxFiling()
        assert filing.validation_errors == []
        assert filing.validation_warnings == []


# --- determine_itr_form() ---


class TestDetermineITRForm:
    def test_salary_only_returns_itr1(self):
        """Salary-only filing with no capital gains and salary <= 50L → ITR-1."""
        filing = TaxFiling()
        filing.salary = SalaryIncome(gross_salary=1200000)  # 12L
        result = filing.determine_itr_form()
        assert result == ITRForm.ITR1

    def test_equity_stcg_returns_itr2(self):
        """Filing with equity STCG → ITR-2."""
        filing = TaxFiling()
        filing.capital_gains = CapitalGains(equity_stcg=50000)
        result = filing.determine_itr_form()
        assert result == ITRForm.ITR2

    def test_equity_ltcg_returns_itr2(self):
        """Filing with equity LTCG → ITR-2."""
        filing = TaxFiling()
        filing.capital_gains = CapitalGains(equity_ltcg=200000)
        result = filing.determine_itr_form()
        assert result == ITRForm.ITR2

    def test_debt_stcg_returns_itr2(self):
        """Filing with debt STCG → ITR-2."""
        filing = TaxFiling()
        filing.capital_gains = CapitalGains(debt_stcg=30000)
        result = filing.determine_itr_form()
        assert result == ITRForm.ITR2

    def test_debt_ltcg_returns_itr2(self):
        """Filing with debt LTCG → ITR-2."""
        filing = TaxFiling()
        filing.capital_gains = CapitalGains(debt_ltcg=75000)
        result = filing.determine_itr_form()
        assert result == ITRForm.ITR2

    def test_property_stcg_returns_itr2(self):
        """Filing with property STCG → ITR-2."""
        filing = TaxFiling()
        filing.capital_gains = CapitalGains(property_stcg=500000)
        result = filing.determine_itr_form()
        assert result == ITRForm.ITR2

    def test_property_ltcg_returns_itr2(self):
        """Filing with property LTCG → ITR-2."""
        filing = TaxFiling()
        filing.capital_gains = CapitalGains(property_ltcg=1000000)
        result = filing.determine_itr_form()
        assert result == ITRForm.ITR2

    def test_equity_transactions_returns_itr2(self):
        """Filing with equity_transactions populated → ITR-2."""
        filing = TaxFiling()
        filing.capital_gains = CapitalGains(
            equity_transactions=[{"isin": "INE123", "sell_value": 100000}]
        )
        result = filing.determine_itr_form()
        assert result == ITRForm.ITR2

    def test_salary_above_50l_returns_itr2(self):
        """Filing with salary > ₹50L (5000000) → ITR-2."""
        filing = TaxFiling()
        filing.salary = SalaryIncome(gross_salary=5000001)
        result = filing.determine_itr_form()
        assert result == ITRForm.ITR2

    def test_salary_exactly_50l_returns_itr1(self):
        """Salary exactly ₹50L (boundary) → ITR-1."""
        filing = TaxFiling()
        filing.salary = SalaryIncome(gross_salary=5000000)
        result = filing.determine_itr_form()
        assert result == ITRForm.ITR1

    def test_updates_itr_form_attribute(self):
        """determine_itr_form() also sets the itr_form attribute on the filing."""
        filing = TaxFiling()
        filing.capital_gains = CapitalGains(equity_stcg=10000)
        filing.determine_itr_form()
        assert filing.itr_form == ITRForm.ITR2


# --- Deductions sec_80c_total ---


class TestDeductions80CTotal:
    def test_sum_below_cap(self):
        """Individual 80C components that sum below ₹1.5L → returns actual sum."""
        d = Deductions(
            epf_contribution=50000,
            ppf_contribution=30000,
            elss_investment=20000,
        )
        assert d.sec_80c_total == 100000

    def test_sum_exactly_at_cap(self):
        """Individual 80C components that sum to exactly ₹1.5L → returns ₹1.5L."""
        d = Deductions(
            epf_contribution=50000,
            ppf_contribution=50000,
            elss_investment=50000,
        )
        assert d.sec_80c_total == 150000

    def test_sum_above_cap(self):
        """Individual 80C components that sum above ₹1.5L → capped at 150000."""
        d = Deductions(
            epf_contribution=80000,
            ppf_contribution=80000,
            elss_investment=50000,
            life_insurance=20000,
        )
        # Raw sum = 230000, should be capped
        assert d.sec_80c_total == 150000

    def test_all_components_zero(self):
        """All 80C components zero → returns 0."""
        d = Deductions()
        assert d.sec_80c_total == 0
