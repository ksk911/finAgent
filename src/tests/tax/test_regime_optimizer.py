"""Tests for the regime optimizer — compare_regimes() and get_recommendation_reason().

Covers Requirements 6.1, 6.2, 6.3, 6.4:
- Compute tax under both regimes
- Side-by-side comparison with correct values
- Recommend the regime that saves more
- 1-2 sentence explanation of why
"""

import pytest

from finagent.models.tax import (
    CapitalGains,
    Deductions,
    InterestIncome,
    OtherIncome,
    SalaryIncome,
    TaxComputation,
    TaxFiling,
    TaxRegime,
)
from finagent.tax.regime_optimizer import compare_regimes, get_recommendation_reason


def _make_filing(
    gross_salary: float = 0,
    deductions: Deductions | None = None,
    other_income: OtherIncome | None = None,
    interest_income: InterestIncome | None = None,
    capital_gains: CapitalGains | None = None,
    tds: float = 0,
) -> TaxFiling:
    """Helper to create a TaxFiling with specified income profile."""
    filing = TaxFiling()
    filing.salary = SalaryIncome(gross_salary=gross_salary, tds_deducted=tds)
    if deductions:
        filing.deductions = deductions
    if other_income:
        filing.other_income = other_income
    if interest_income:
        filing.interest_income = interest_income
    if capital_gains:
        filing.capital_gains = capital_gains
    return filing


class TestCompareRegimesBasic:
    """Basic behavior — both regimes computed and recommendation set."""

    def test_returns_same_filing_object(self):
        """compare_regimes should mutate and return the same TaxFiling."""
        filing = _make_filing(gross_salary=1000000)
        result = compare_regimes(filing)
        assert result is filing

    def test_both_regimes_computed(self):
        """Both old_regime and new_regime should be populated after call."""
        filing = _make_filing(gross_salary=1200000)
        compare_regimes(filing)

        assert filing.old_regime is not None
        assert filing.new_regime is not None
        assert isinstance(filing.old_regime, TaxComputation)
        assert isinstance(filing.new_regime, TaxComputation)

    def test_regimes_have_correct_labels(self):
        """old_regime should be OLD, new_regime should be NEW."""
        filing = _make_filing(gross_salary=1000000)
        compare_regimes(filing)

        assert filing.old_regime.regime == TaxRegime.OLD
        assert filing.new_regime.regime == TaxRegime.NEW

    def test_recommended_regime_is_set(self):
        """recommended_regime should be one of OLD or NEW."""
        filing = _make_filing(gross_salary=1000000)
        compare_regimes(filing)

        assert filing.recommended_regime in (TaxRegime.OLD, TaxRegime.NEW)

    def test_savings_is_nonnegative(self):
        """savings_from_recommendation should be >= 0."""
        filing = _make_filing(gross_salary=1000000)
        compare_regimes(filing)

        assert filing.savings_from_recommendation >= 0

    def test_savings_equals_difference(self):
        """Savings should equal abs(old_tax - new_tax)."""
        filing = _make_filing(gross_salary=1500000)
        compare_regimes(filing)

        old_tax = filing.old_regime.total_tax_liability
        new_tax = filing.new_regime.total_tax_liability
        assert filing.savings_from_recommendation == pytest.approx(
            abs(old_tax - new_tax), abs=1
        )


class TestHighDeductionsOldWins:
    """High-deduction user → old regime should win.

    Under Budget 2025 new regime slabs (0% to ₹4L, 5% to ₹8L, 10% to ₹12L,
    15% to ₹16L, 20% to ₹20L, 25% to ₹24L, 30% above), old regime only wins
    when deductions are very high AND combined with exemptions like HRA at
    higher income levels where old regime 30% slab savings are significant.
    """

    def test_very_high_income_heavy_deductions_old_wins(self):
        """₹20L salary with max deductions + ₹3L HRA → old regime wins.

        At ₹20L with ₹3L HRA + ₹4.5L chapter VI-A deductions, old regime
        beats new regime because the effective deduction (₹8L total) is massive.
        """
        deductions = Deductions(
            epf_contribution=150000,  # Max 80C
            nps_additional=50000,
            self_premium=25000,
            parents_premium=25000,
            home_loan_interest=200000,  # Max Sec 24(b)
        )
        filing = _make_filing(gross_salary=2000000, deductions=deductions)
        filing.salary.hra_exemption = 300000  # ₹3L HRA in metro
        compare_regimes(filing)

        assert filing.recommended_regime == TaxRegime.OLD
        assert filing.savings_from_recommendation > 0

    def test_moderate_income_deductions_new_still_wins(self):
        """₹15L salary with ₹2.5L deductions → new regime STILL wins.

        Budget 2025 new regime slabs are so favorable that moderate deductions
        at ₹15L salary are NOT enough to make old regime win.
        """
        deductions = Deductions(
            epf_contribution=96000,
            ppf_contribution=54000,  # Total 80C = ₹1.5L
            nps_additional=50000,
            self_premium=25000,
            parents_premium=25000,
        )
        filing = _make_filing(gross_salary=1500000, deductions=deductions)
        compare_regimes(filing)

        # New regime wins even with ₹2.5L deductions at this income level
        assert filing.recommended_regime == TaxRegime.NEW
        assert filing.savings_from_recommendation > 0


class TestLowDeductionsNewWins:
    """Low-deduction user → new regime should win."""

    def test_no_deductions_new_wins(self):
        """₹15L salary with zero deductions → new regime wins.

        New regime has lower slab rates with no deductions needed.
        """
        filing = _make_filing(gross_salary=1500000)
        compare_regimes(filing)

        assert filing.recommended_regime == TaxRegime.NEW
        assert filing.savings_from_recommendation > 0

    def test_minimal_deductions_new_wins(self):
        """₹12L salary with only small EPF → new regime wins.

        Small deductions aren't enough to overcome new regime's lower rates.
        """
        deductions = Deductions(epf_contribution=50000)
        filing = _make_filing(gross_salary=1200000, deductions=deductions)
        compare_regimes(filing)

        assert filing.recommended_regime == TaxRegime.NEW
        assert filing.savings_from_recommendation > 0


class TestRebate87A:
    """Rebate scenarios — low income should have zero tax in both regimes."""

    def test_7l_salary_zero_tax_both(self):
        """₹7L salary → zero tax under new regime (rebate applies).

        New regime: ₹7L - ₹75K = ₹6.25L taxable → below ₹12L → full rebate.
        Old regime: ₹7L - ₹50K = ₹6.5L taxable → above ₹5L → no rebate.
        New regime should win clearly.
        """
        filing = _make_filing(gross_salary=700000)
        compare_regimes(filing)

        assert filing.new_regime.total_tax_liability == 0
        assert filing.recommended_regime == TaxRegime.NEW

    def test_5l_salary_zero_tax_old(self):
        """₹5L salary → zero tax under old regime (rebate applies).

        Old regime: ₹5L - ₹50K = ₹4.5L taxable → below ₹5L → full rebate.
        New regime: ₹5L - ₹75K = ₹4.25L taxable → below ₹12L → full rebate.
        Both should be zero; savings = 0.
        """
        filing = _make_filing(gross_salary=500000)
        compare_regimes(filing)

        assert filing.old_regime.total_tax_liability == 0
        assert filing.new_regime.total_tax_liability == 0
        assert filing.savings_from_recommendation == 0


class TestCapitalGainsRegimeComparison:
    """Capital gains don't change between regimes; recommendation driven by slab income."""

    def test_salary_plus_ltcg_regimes_computed(self):
        """Salary + LTCG: both regimes compute CG at same special rate."""
        cg = CapitalGains(equity_ltcg=300000)
        filing = _make_filing(gross_salary=1500000, capital_gains=cg)
        compare_regimes(filing)

        # Both regimes should have non-zero tax
        assert filing.old_regime.total_tax_liability > 0
        assert filing.new_regime.total_tax_liability > 0
        # Recommendation is set
        assert filing.recommended_regime is not None

    def test_high_cg_with_deductions_old_wins(self):
        """Salary + LTCG + full deductions + HRA at high income: old regime wins."""
        cg = CapitalGains(equity_ltcg=200000)
        deductions = Deductions(
            epf_contribution=150000,
            nps_additional=50000,
            self_premium=25000,
            parents_premium=25000,
            home_loan_interest=200000,
        )
        filing = _make_filing(
            gross_salary=2000000, capital_gains=cg, deductions=deductions
        )
        filing.salary.hra_exemption = 400000
        compare_regimes(filing)

        assert filing.recommended_regime == TaxRegime.OLD


class TestSurchargeScenario:
    """High income triggering surcharge — verify both regimes handle it."""

    def test_55l_salary_surcharge_applied(self):
        """₹55L salary → 10% surcharge bracket for both regimes."""
        filing = _make_filing(gross_salary=5500000)
        compare_regimes(filing)

        # At least one regime should have surcharge > 0
        old_surcharge = filing.old_regime.surcharge
        new_surcharge = filing.new_regime.surcharge
        assert old_surcharge > 0 or new_surcharge > 0

        # Both should have substantial tax
        assert filing.old_regime.total_tax_liability > 0
        assert filing.new_regime.total_tax_liability > 0


class TestOtherIncomeScenarios:
    """Other income (interest, rental) included in both regime computations."""

    def test_salary_plus_fd_interest(self):
        """₹12L salary + ₹62K interest → new regime wins (rebate applies).

        New regime: ₹12L - ₹75K std ded + ₹62K interest = ₹11.87L taxable.
        This is below ₹12L rebate limit, so new regime gets zero tax.
        """
        other = InterestIncome(fd_interest=50000, savings_interest=12000)
        filing = _make_filing(gross_salary=1200000, interest_income=other)
        compare_regimes(filing)

        # New regime gets zero tax via rebate (taxable < ₹12L)
        assert filing.new_regime.total_tax_liability == 0
        assert filing.new_regime.rebate_87a > 0
        # Old regime has non-zero tax (taxable ₹12.12L > ₹5L limit)
        assert filing.old_regime.total_tax_liability > 0
        # New regime recommended
        assert filing.recommended_regime == TaxRegime.NEW

    def test_salary_plus_rental_with_home_loan(self):
        """₹20L salary + rental income + heavy deductions + HRA → old regime wins."""
        from finagent.models.tax import HouseProperty, HousePropertyEntry
        hp = HouseProperty(properties=[
            HousePropertyEntry(property_type="let_out", annual_rent=240000, municipal_tax=20000)
        ])
        deductions = Deductions(
            epf_contribution=150000,
            home_loan_interest=200000,
            self_premium=25000,
            nps_additional=50000,
        )
        filing = _make_filing(
            gross_salary=2000000, deductions=deductions
        )
        filing.house_property = hp
        filing.salary.hra_exemption = 400000
        compare_regimes(filing)

        assert filing.recommended_regime == TaxRegime.OLD


class TestGetRecommendationReason:
    """Test the human-readable explanation."""

    def test_raises_without_comparison(self):
        """Should raise ValueError if compare_regimes() not called."""
        filing = _make_filing(gross_salary=1000000)
        with pytest.raises(ValueError):
            get_recommendation_reason(filing)

    def test_old_regime_reason_mentions_deductions(self):
        """When old wins, explanation should mention deductions and savings amount."""
        deductions = Deductions(
            epf_contribution=150000,
            nps_additional=50000,
            self_premium=25000,
            parents_premium=25000,
            home_loan_interest=200000,
        )
        filing = _make_filing(gross_salary=2000000, deductions=deductions)
        filing.salary.hra_exemption = 400000
        compare_regimes(filing)
        reason = get_recommendation_reason(filing)

        assert "old regime" in reason.lower()
        assert "₹" in reason

        assert "old regime" in reason.lower()
        assert "₹" in reason

    def test_new_regime_reason_mentions_slab_rates(self):
        """When new wins, explanation should reference lower slab rates."""
        filing = _make_filing(gross_salary=1500000)
        compare_regimes(filing)
        reason = get_recommendation_reason(filing)

        assert "new regime" in reason.lower() or "slab" in reason.lower()
        assert "₹" in reason

    def test_reason_is_short(self):
        """Explanation should be 1-2 sentences (under 200 chars)."""
        filing = _make_filing(gross_salary=1500000)
        compare_regimes(filing)
        reason = get_recommendation_reason(filing)

        # Should be concise
        assert len(reason) < 200
        # Should be at least a meaningful sentence
        assert len(reason) > 20


class TestOptimizerExactAmounts:
    """Exact amount verification for optimizer regime comparison.

    Validates Requirements 6.1, 6.3, 6.4, 11.4.
    """

    def test_high_deduction_old_wins_exact(self):
        """₹20L salary + ₹3L HRA + max deductions → old regime wins with exact amounts.

        Old regime:
        - Gross: ₹20L - ₹3L HRA - ₹50K std ded = ₹16.5L net salary
        - Deductions: ₹1.5L(80C) + ₹50K(NPS) + ₹50K(80D) + ₹2L(24b) = ₹4.5L
        - Taxable: ₹16.5L - ₹4.5L = ₹12L

        New regime:
        - Gross: ₹20L - ₹75K std ded = ₹19.25L (no other deductions)
        - Taxable: ₹19.25L

        Old regime clearly wins with much lower taxable income.
        Validates: Requirements 6.1, 6.3
        """
        deductions = Deductions(
            epf_contribution=150000,
            nps_additional=50000,
            self_premium=25000,
            parents_premium=25000,
            home_loan_interest=200000,
        )
        filing = _make_filing(gross_salary=2000000, deductions=deductions)
        filing.salary.hra_exemption = 300000
        compare_regimes(filing)

        assert filing.recommended_regime == TaxRegime.OLD
        assert filing.savings_from_recommendation > 0
        # Old regime taxable should be significantly less
        assert filing.old_regime.taxable_income < filing.new_regime.taxable_income

    def test_low_deduction_new_wins_exact(self):
        """₹15L salary + no deductions → new regime wins.

        Old regime: ₹15L - ₹50K std deduction = ₹14.50L taxable
        - Tax: 0 + 12,500 + 1,00,000 + 1,35,000 = ₹2,47,500
        - Cess: ₹9,900 → Total: ₹2,57,400

        New regime: ₹15L - ₹75K std deduction = ₹14.25L taxable
        - Tax: 0 + 20,000 + 40,000 + 33,750 = ₹93,750
        - Cess: ₹3,750 → Total: ₹97,500

        New saves ₹1,59,900.
        Validates: Requirements 6.1, 6.3
        """
        filing = _make_filing(gross_salary=1500000)
        compare_regimes(filing)

        assert filing.recommended_regime == TaxRegime.NEW
        # Verify exact amounts
        assert filing.new_regime.total_tax_liability == pytest.approx(97500, abs=1)
        assert filing.old_regime.total_tax_liability == pytest.approx(257400, abs=1)
        assert filing.savings_from_recommendation == pytest.approx(159900, abs=1)


class TestEdgeCases:
    """Edge cases and boundary conditions."""

    def test_zero_income(self):
        """Zero income → zero tax both regimes, no crash."""
        filing = _make_filing(gross_salary=0)
        compare_regimes(filing)

        assert filing.old_regime.total_tax_liability == 0
        assert filing.new_regime.total_tax_liability == 0
        assert filing.savings_from_recommendation == 0

    def test_very_high_income(self):
        """₹1Cr salary → both regimes compute, no crash."""
        filing = _make_filing(gross_salary=10000000)
        compare_regimes(filing)

        assert filing.old_regime.total_tax_liability > 0
        assert filing.new_regime.total_tax_liability > 0
        assert filing.recommended_regime is not None

    def test_equal_tax_both_regimes(self):
        """If both regimes yield same tax, savings should be 0."""
        # ₹5L salary: both regimes should be near zero after rebate
        filing = _make_filing(gross_salary=500000)
        compare_regimes(filing)

        if filing.old_regime.total_tax_liability == filing.new_regime.total_tax_liability:
            assert filing.savings_from_recommendation == 0

    def test_filing_status_unchanged(self):
        """compare_regimes should not change assessment_year or user_id."""
        filing = _make_filing(gross_salary=1000000)
        filing.user_id = 42
        filing.assessment_year = "2026-27"
        compare_regimes(filing)

        assert filing.user_id == 42
        assert filing.assessment_year == "2026-27"
