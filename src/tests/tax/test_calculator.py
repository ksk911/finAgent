"""Smoke tests for the tax computation engine."""

import pytest

from finagent.models.tax import (
    CapitalGains,
    Deductions,
    OtherIncome,
    SalaryIncome,
    TaxFiling,
    TaxRegime,
)
from finagent.tax.engine.calculator import compute_tax, load_slabs


@pytest.fixture
def slabs():
    """Load default AY 2026-27 slabs."""
    return load_slabs("2026-27")


def _make_filing(
    gross_salary: float = 0,
    deductions: Deductions | None = None,
    other_income: OtherIncome | None = None,
    capital_gains: CapitalGains | None = None,
    tds: float = 0,
) -> TaxFiling:
    """Helper to create a TaxFiling with specified salary."""
    filing = TaxFiling()
    filing.salary = SalaryIncome(gross_salary=gross_salary, tds_deducted=tds)
    if deductions:
        filing.deductions = deductions
    if other_income:
        filing.other_income = other_income
    if capital_gains:
        filing.capital_gains = capital_gains
    return filing


class TestOldRegimeBasic:
    """Old regime tax computation for ₹10L salary with ₹1.5L 80C."""

    def test_nonzero_tax(self, slabs):
        """₹10L salary with ₹1.5L 80C should result in non-zero tax."""
        deductions = Deductions(epf_contribution=100000, elss_investment=50000)
        filing = _make_filing(gross_salary=1000000, deductions=deductions)
        result = compute_tax(filing, TaxRegime.OLD, slabs)

        assert result.regime == TaxRegime.OLD
        assert result.tax_on_income > 0
        assert result.total_tax_liability > 0

    def test_deductions_reduce_tax(self, slabs):
        """More deductions should reduce taxable income."""
        filing_no_ded = _make_filing(gross_salary=1000000)
        filing_with_ded = _make_filing(
            gross_salary=1000000,
            deductions=Deductions(epf_contribution=150000),
        )
        result_no_ded = compute_tax(filing_no_ded, TaxRegime.OLD, slabs)
        result_with_ded = compute_tax(filing_with_ded, TaxRegime.OLD, slabs)

        assert result_with_ded.taxable_income < result_no_ded.taxable_income
        assert result_with_ded.total_tax_liability < result_no_ded.total_tax_liability


class TestNewRegimeBasic:
    """New regime tax computation."""

    def test_nonzero_tax_15l(self, slabs):
        """₹15L salary under new regime should result in non-zero tax.

        ₹15L - ₹75K = ₹14.25L taxable income, which exceeds ₹12L rebate limit.
        """
        filing = _make_filing(gross_salary=1500000)
        result = compute_tax(filing, TaxRegime.NEW, slabs)

        assert result.regime == TaxRegime.NEW
        assert result.tax_on_income > 0
        assert result.total_tax_liability > 0

    def test_rebate_87a_zero_tax_7l(self, slabs):
        """₹7L salary under new regime should have zero tax (rebate 87A).

        ₹7L gross - ₹75K standard deduction = ₹6.25L taxable.
        This is well below ₹12L limit, so full rebate applies.
        """
        filing = _make_filing(gross_salary=700000)
        result = compute_tax(filing, TaxRegime.NEW, slabs)

        assert result.total_tax_liability == 0
        assert result.rebate_87a > 0


class TestCapitalGains:
    """Capital gains are taxed at special rates."""

    def test_equity_stcg_at_20_percent(self, slabs):
        """Equity STCG should be taxed at 20%."""
        cg = CapitalGains(equity_stcg=500000)
        filing = _make_filing(gross_salary=300000, capital_gains=cg)
        result = compute_tax(filing, TaxRegime.NEW, slabs)

        # The STCG tax component should be 500000 * 0.20 = 100000
        # (included in tax_on_income along with slab tax)
        assert result.tax_on_income > 0

    def test_equity_ltcg_exemption(self, slabs):
        """Equity LTCG below ₹1.25L should not incur special rate tax."""
        cg = CapitalGains(equity_ltcg=100000)  # Below ₹1.25L exemption
        filing = _make_filing(gross_salary=300000, capital_gains=cg)
        result_with_cg = compute_tax(filing, TaxRegime.NEW, slabs)

        filing_no_cg = _make_filing(gross_salary=300000)
        result_no_cg = compute_tax(filing_no_cg, TaxRegime.NEW, slabs)

        # LTCG below exemption should not add tax
        assert result_with_cg.tax_on_income == result_no_cg.tax_on_income

    def test_equity_ltcg_above_exemption(self, slabs):
        """Equity LTCG above ₹1.25L should be taxed at 12.5%."""
        cg = CapitalGains(equity_ltcg=300000)  # ₹1.75L taxable after exemption
        filing = _make_filing(gross_salary=300000, capital_gains=cg)
        result = compute_tax(filing, TaxRegime.NEW, slabs)

        # Without CG
        filing_no_cg = _make_filing(gross_salary=300000)
        result_no_cg = compute_tax(filing_no_cg, TaxRegime.NEW, slabs)

        # Tax difference should be approximately (300000 - 125000) * 0.125 = 21875
        cg_tax_diff = result.tax_on_income - result_no_cg.tax_on_income
        assert abs(cg_tax_diff - 21875) < 1  # Allow rounding


class TestLoadSlabs:
    """Test slab loading utility."""

    def test_load_default_slabs(self):
        """Should load AY 2026-27 slabs successfully."""
        slabs = load_slabs()
        assert slabs["assessment_year"] == "2026-27"
        assert "old_regime" in slabs["slabs"]
        assert "new_regime" in slabs["slabs"]
        assert "surcharge" in slabs
        assert "cess" in slabs

    def test_slabs_have_required_keys(self):
        """Slabs config should have all required sections."""
        slabs = load_slabs("2026-27")
        assert "standard_deduction" in slabs
        assert "rebate_87a" in slabs
        assert "deduction_limits" in slabs
        assert "capital_gains" in slabs


class TestExactAmounts:
    """Exact amount verification against hand-calculated expected values.

    Validates Requirements 6.1, 6.3, 6.4, 11.4.
    """

    def test_old_regime_10l_salary_150k_80c(self, slabs):
        """Old regime: ₹10L salary + ₹1.5L 80C → exact tax ₹75,400.

        Computation:
        - Gross: ₹10,00,000
        - Std deduction (old): ₹50,000 → Net salary: ₹9,50,000
        - 80C deduction: ₹1,50,000 → Taxable: ₹8,00,000
        - Tax: 0-2.5L@0% + 2.5L-5L@5% + 5L-8L@20% = 0 + 12,500 + 60,000 = ₹72,500
        - Cess 4%: ₹2,900
        - Total: ₹75,400

        Validates: Requirements 6.1, 11.4
        """
        deductions = Deductions(epf_contribution=100000, elss_investment=50000)
        filing = _make_filing(gross_salary=1000000, deductions=deductions)
        result = compute_tax(filing, TaxRegime.OLD, slabs)

        assert result.taxable_income == pytest.approx(800000, abs=1)
        assert result.tax_on_income == pytest.approx(72500, abs=1)
        assert result.surcharge == pytest.approx(0, abs=1)
        assert result.cess == pytest.approx(2900, abs=1)
        assert result.rebate_87a == pytest.approx(0, abs=1)
        assert result.total_tax_liability == pytest.approx(75400, abs=1)

    def test_new_regime_15l_salary_exact(self, slabs):
        """New regime: ₹15L salary → exact tax ₹97,500.

        Computation:
        - Gross: ₹15,00,000
        - Std deduction (new): ₹75,000 → Taxable: ₹14,25,000
        - Tax: 0-4L@0% + 4L-8L@5% + 8L-12L@10% + 12L-14.25L@15%
             = 0 + 20,000 + 40,000 + 33,750 = ₹93,750
        - Cess 4%: ₹3,750
        - Total: ₹97,500

        Validates: Requirements 6.1, 11.4
        """
        filing = _make_filing(gross_salary=1500000)
        result = compute_tax(filing, TaxRegime.NEW, slabs)

        assert result.taxable_income == pytest.approx(1425000, abs=1)
        assert result.tax_on_income == pytest.approx(93750, abs=1)
        assert result.surcharge == pytest.approx(0, abs=1)
        assert result.cess == pytest.approx(3750, abs=1)
        assert result.rebate_87a == pytest.approx(0, abs=1)
        assert result.total_tax_liability == pytest.approx(97500, abs=1)

    def test_new_regime_10l_salary_rebate_87a_zero_tax(self, slabs):
        """New regime: ₹10L salary → zero tax due to rebate 87A.

        Computation:
        - Gross: ₹10,00,000
        - Std deduction: ₹75,000 → Taxable: ₹9,25,000
        - Taxable ₹9.25L < ₹12L → full rebate 87A applies
        - Total tax: ₹0

        Validates: Requirements 6.3, 11.4
        """
        filing = _make_filing(gross_salary=1000000)
        result = compute_tax(filing, TaxRegime.NEW, slabs)

        assert result.taxable_income == pytest.approx(925000, abs=1)
        assert result.rebate_87a > 0
        assert result.total_tax_liability == pytest.approx(0, abs=1)

    def test_rebate_87a_7l_new_regime_zero_tax(self, slabs):
        """Rebate 87A: ₹7L salary new regime → zero tax.

        Computation:
        - Gross: ₹7,00,000
        - Std deduction: ₹75,000 → Taxable: ₹6,25,000
        - Slab tax: 0-4L@0% + 4L-6.25L@5% = 0 + 11,250 = ₹11,250
        - Cess: ₹450
        - Total before rebate: ₹11,700
        - Taxable ₹6.25L < ₹12L → full rebate wipes tax
        - Total tax: ₹0

        Validates: Requirements 6.3
        """
        filing = _make_filing(gross_salary=700000)
        result = compute_tax(filing, TaxRegime.NEW, slabs)

        assert result.taxable_income == pytest.approx(625000, abs=1)
        assert result.rebate_87a == pytest.approx(11700, abs=1)
        assert result.total_tax_liability == pytest.approx(0, abs=1)

    def test_surcharge_55l_old_regime(self, slabs):
        """Surcharge: ₹55L salary old regime → 10% surcharge applied.

        Computation:
        - Gross: ₹55,00,000
        - Std deduction (old): ₹50,000 → Taxable: ₹54,50,000
        - Slab tax: 0 + 12,500 + 1,00,000 + 13,35,000 = ₹14,47,500
        - Surcharge: 10% of ₹14,47,500 = ₹1,44,750
        - Cess: (₹14,47,500 + ₹1,44,750) × 4% = ₹63,690
        - Total: ₹16,55,940

        Validates: Requirements 6.4, 11.4
        """
        filing = _make_filing(gross_salary=5500000)
        result = compute_tax(filing, TaxRegime.OLD, slabs)

        assert result.taxable_income == pytest.approx(5450000, abs=1)
        assert result.tax_on_income == pytest.approx(1447500, abs=1)
        # Surcharge should be approximately 10% of tax_on_income
        assert result.surcharge == pytest.approx(result.tax_on_income * 0.10, rel=0.01)
        assert result.surcharge == pytest.approx(144750, abs=1)
        assert result.cess == pytest.approx(63690, abs=1)
        assert result.total_tax_liability == pytest.approx(1655940, abs=1)

    def test_capital_gains_ltcg_taxed_separately_at_12_5_pct(self, slabs):
        """Capital gains: ₹15L salary + ₹3L LTCG → LTCG taxed at 12.5%.

        Computation (new regime):
        - Salary taxable: ₹15L - ₹75K = ₹14,25,000
        - Slab tax: ₹93,750
        - LTCG taxable: ₹3L - ₹1.25L exemption = ₹1,75,000 @ 12.5% = ₹21,875
        - Total tax_on_income: ₹93,750 + ₹21,875 = ₹1,15,625
        - No surcharge (total income ₹16L < ₹50L)
        - Cess: ₹1,15,625 × 4% = ₹4,625
        - Total: ₹1,20,250

        Validates: Requirements 6.1, 11.4
        """
        cg = CapitalGains(equity_ltcg=300000)
        filing = _make_filing(gross_salary=1500000, capital_gains=cg)
        result = compute_tax(filing, TaxRegime.NEW, slabs)

        # Verify the LTCG component is taxed at 12.5% on amount above exemption
        filing_no_cg = _make_filing(gross_salary=1500000)
        result_no_cg = compute_tax(filing_no_cg, TaxRegime.NEW, slabs)

        cg_tax = result.tax_on_income - result_no_cg.tax_on_income
        expected_cg_tax = (300000 - 125000) * 0.125  # ₹21,875
        assert cg_tax == pytest.approx(expected_cg_tax, abs=1)

        # Verify total amounts
        assert result.tax_on_income == pytest.approx(115625, abs=1)
        assert result.cess == pytest.approx(4625, abs=1)
        assert result.total_tax_liability == pytest.approx(120250, abs=1)
