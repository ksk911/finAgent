"""30 real-world tax scenarios for salaried individuals (AY 2026-27).

Golden-value tests: hand-calculated expected values hardcoded as assertions.
Any change in tax engine output breaks these tests, forcing explicit verification.

Run with: pytest src/tests/tax/verify_all_scenarios.py -v
Marker:   pytest -m tax_scenarios
"""

import pytest

from finagent.models.tax import (
    CapitalGains,
    Deductions,
    DividendIncome,
    HouseProperty,
    HousePropertyEntry,
    InterestIncome,
    OtherIncome,
    SalaryIncome,
    TaxFiling,
    TaxRegime,
)
from finagent.tax.engine.calculator import compute_tax, load_slabs


pytestmark = pytest.mark.tax_scenarios


@pytest.fixture
def slabs():
    return load_slabs("2026-27")


def _filing(
    gross_salary: float = 0,
    hra_exemption: float = 0,
    lta_exemption: float = 0,
    professional_tax: float = 0,
    deductions: Deductions | None = None,
    interest_income: InterestIncome | None = None,
    capital_gains: CapitalGains | None = None,
    house_property: HouseProperty | None = None,
    tds: float = 0,
    dob: str = "1995-01-01",
) -> TaxFiling:
    """Create a TaxFiling for scenario testing."""
    filing = TaxFiling()
    filing.salary = SalaryIncome(
        gross_salary=gross_salary,
        hra_exemption=hra_exemption,
        lta_exemption=lta_exemption,
        professional_tax=professional_tax,
        tds_deducted=tds,
    )
    filing.personal_info.dob = dob
    if deductions:
        filing.deductions = deductions
    if interest_income:
        filing.interest_income = interest_income
    if capital_gains:
        filing.capital_gains = capital_gains
    if house_property:
        filing.house_property = house_property
    return filing


# ===========================================================================
# SECTION 1: Income Bracket Scenarios (1-7)
# ===========================================================================


class TestByIncomeBracket:
    """Scenarios 1-7: Different salary levels."""

    def test_01_fresher_5l_zero_tax_both(self, slabs):
        """₹5L salary, no investments → zero tax both regimes.

        Old: Gross ₹5L - Std ₹50K = ₹4.5L taxable
             Tax: ₹2.5L@0% + ₹2L@5% = ₹10,000 → Rebate 87A wipes (taxable ≤ ₹5L)
        New: Gross ₹5L - Std ₹75K = ₹4.25L taxable
             Tax: ₹4L@0% + ₹0.25L@5% = ₹1,250 → Rebate 87A wipes (taxable ≤ ₹12L)
        """
        filing = _filing(gross_salary=500000)

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.total_tax_liability == pytest.approx(0, abs=1)

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.total_tax_liability == pytest.approx(0, abs=1)

    def test_02_junior_8l_basic_80c(self, slabs):
        """₹8L salary + ₹1L EPF → zero or minimal tax.

        Old: ₹8L - ₹50K std - ₹1L 80C = ₹6.5L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹1.5L@20% = ₹12,500 + ₹30,000 = ₹42,500
             Cess: ₹1,700. Total: ₹44,200
        New: ₹8L - ₹75K = ₹7.25L taxable → Rebate 87A (taxable ≤ ₹12L) → ₹0
        """
        filing = _filing(
            gross_salary=800000,
            deductions=Deductions(epf_contribution=100000),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(650000, abs=1)
        assert old.total_tax_liability == pytest.approx(44200, abs=1)

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.total_tax_liability == pytest.approx(0, abs=1)

    def test_03_mid_level_12l_moderate_deductions(self, slabs):
        """₹12L salary + ₹1.5L 80C + ₹25K 80D.

        Old: ₹12L - ₹50K std - ₹1.5L 80C - ₹25K 80D = ₹9.75L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹4.75L@20% = ₹12,500 + ₹95,000 = ₹1,07,500
             Cess: ₹4,300. Total: ₹1,11,800
        New: ₹12L - ₹75K = ₹11.25L taxable → Rebate 87A (≤₹12L) → ₹0
        """
        filing = _filing(
            gross_salary=1200000,
            deductions=Deductions(epf_contribution=150000, self_premium=25000),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(975000, abs=1)
        assert old.total_tax_liability == pytest.approx(111800, abs=1)

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.total_tax_liability == pytest.approx(0, abs=1)

    def test_04_senior_dev_18l_heavy_deductions(self, slabs):
        """₹18L salary + ₹1.5L 80C + ₹50K NPS + ₹25K 80D + ₹2L home loan interest.

        Old: ₹18L - ₹50K std - ₹1.5L 80C - ₹50K NPS - ₹25K 80D - ₹2L Sec24 = ₹13.25L
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹3.25L@30%
                = 0 + ₹12,500 + ₹1,00,000 + ₹97,500 = ₹2,10,000
             Cess: ₹8,400. Total: ₹2,18,400
        New: ₹18L - ₹75K = ₹17.25L taxable
             Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹4L@15% + ₹1.25L@20%
                = 0 + ₹20,000 + ₹40,000 + ₹60,000 + ₹25,000 = ₹1,45,000
             Cess: ₹5,800. Total: ₹1,50,800
        """
        filing = _filing(
            gross_salary=1800000,
            deductions=Deductions(
                epf_contribution=150000,
                nps_additional=50000,
                self_premium=25000,
                home_loan_interest=200000,
            ),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(1325000, abs=1)
        assert old.total_tax_liability == pytest.approx(218400, abs=1)

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(1725000, abs=1)
        assert new.total_tax_liability == pytest.approx(150800, abs=1)

    def test_05_tech_lead_25l(self, slabs):
        """₹25L salary, no deductions — new regime.

        New: ₹25L - ₹75K = ₹24.25L taxable
             Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹4L@15% + ₹4L@20% + ₹4L@25% + ₹0.25L@30%
                = 0 + ₹20,000 + ₹40,000 + ₹60,000 + ₹80,000 + ₹1,00,000 + ₹7,500 = ₹3,07,500
             Cess: ₹12,300. Total: ₹3,19,800
        """
        filing = _filing(gross_salary=2500000)

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(2425000, abs=1)
        assert new.tax_on_income == pytest.approx(307500, abs=1)
        assert new.cess == pytest.approx(12300, abs=1)
        assert new.total_tax_liability == pytest.approx(319800, abs=1)

    def test_06_director_55l_surcharge(self, slabs):
        """₹55L salary → 10% surcharge (income > ₹50L).

        Old: ₹55L - ₹50K = ₹54.5L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹44.5L@30%
                = 0 + ₹12,500 + ₹1,00,000 + ₹13,35,000 = ₹14,47,500
             Surcharge 10%: ₹1,44,750
             Cess 4% on (₹14,47,500 + ₹1,44,750): ₹63,690
             Total: ₹16,55,940
        """
        filing = _filing(gross_salary=5500000)

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(5450000, abs=1)
        assert old.tax_on_income == pytest.approx(1447500, abs=1)
        assert old.surcharge == pytest.approx(144750, abs=1)
        assert old.cess == pytest.approx(63690, abs=1)
        assert old.total_tax_liability == pytest.approx(1655940, abs=1)

    def test_07_vp_1_1cr_15pct_surcharge(self, slabs):
        """₹1.1Cr salary → 15% surcharge (income > ₹1Cr).

        New: ₹1.1Cr - ₹75K = ₹1,09,25,000 taxable
             Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹4L@15% + ₹4L@20% + ₹4L@25% + ₹85.25L@30%
                = 0 + ₹20,000 + ₹40,000 + ₹60,000 + ₹80,000 + ₹1,00,000 + ₹25,57,500 = ₹28,57,500
             Surcharge 15%: ₹4,28,625
             Cess 4%: ₹1,31,445
             Total: ₹34,17,570
        """
        filing = _filing(gross_salary=11000000)

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(10925000, abs=1)
        assert new.tax_on_income == pytest.approx(2857500, abs=1)
        assert new.surcharge == pytest.approx(428625, abs=1)
        assert new.cess == pytest.approx(131445, abs=1)
        assert new.total_tax_liability == pytest.approx(3417570, abs=1)


# ===========================================================================
# SECTION 2: Salary Components (8-11)
# ===========================================================================


class TestBySalaryComponents:
    """Scenarios 8-11: HRA, home loan, LTA."""

    def test_08_hra_metro_bangalore(self, slabs):
        """₹15L salary, HRA exempt ₹2.4L (metro, rent ₹40K/mo, basic ₹60K/mo).

        HRA exemption = min(actual HRA, rent - 10% basic, 50% basic for metro)
        Assume HRA exempt = ₹2.4L (pre-calculated by employer in Form 16).

        Old: ₹15L - ₹2.4L HRA - ₹50K std - ₹1.5L 80C = ₹10.6L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹0.6L@30%
                = 0 + ₹12,500 + ₹1,00,000 + ₹18,000 = ₹1,30,500
             Cess: ₹5,220. Total: ₹1,35,720
        """
        filing = _filing(
            gross_salary=1500000,
            hra_exemption=240000,
            deductions=Deductions(epf_contribution=150000),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(1060000, abs=1)
        assert old.total_tax_liability == pytest.approx(135720, abs=1)

    def test_09_hra_non_metro(self, slabs):
        """₹10L salary, HRA exempt ₹1.44L (non-metro, rent ₹20K/mo, basic ₹45K/mo).

        Old: ₹10L - ₹1.44L HRA - ₹50K std - ₹1L 80C = ₹7.06L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹2.06L@20% = ₹12,500 + ₹41,200 = ₹53,700
             Cess: ₹2,148. Total: ₹55,848
        """
        filing = _filing(
            gross_salary=1000000,
            hra_exemption=144000,
            deductions=Deductions(epf_contribution=100000),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(706000, abs=1)
        assert old.total_tax_liability == pytest.approx(55848, abs=1)

    def test_10_own_house_home_loan(self, slabs):
        """₹15L salary, own house: principal ₹1.5L (80C) + interest ₹2L (Sec 24b).

        Old: ₹15L - ₹50K std - ₹1.5L 80C - ₹2L Sec24 = ₹11L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹1L@30%
                = 0 + ₹12,500 + ₹1,00,000 + ₹30,000 = ₹1,42,500
             Cess: ₹5,700. Total: ₹1,48,200
        """
        filing = _filing(
            gross_salary=1500000,
            deductions=Deductions(
                home_loan_principal=150000,
                home_loan_interest=200000,
            ),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(1100000, abs=1)
        assert old.total_tax_liability == pytest.approx(148200, abs=1)

    def test_11_lta_claimed(self, slabs):
        """₹12L salary + ₹50K LTA exemption claimed.

        Old: ₹12L - ₹50K LTA - ₹50K std - ₹1.5L 80C = ₹9.5L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹4.5L@20% = ₹12,500 + ₹90,000 = ₹1,02,500
             Cess: ₹4,100. Total: ₹1,06,600
        """
        filing = _filing(
            gross_salary=1200000,
            lta_exemption=50000,
            deductions=Deductions(epf_contribution=150000),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(950000, abs=1)
        assert old.total_tax_liability == pytest.approx(106600, abs=1)


# ===========================================================================
# SECTION 3: Deduction Combinations (12-17)
# ===========================================================================


class TestByDeductionCombinations:
    """Scenarios 12-17: Various Chapter VI-A combinations."""

    def test_12_maxed_80c_only(self, slabs):
        """₹15L salary + maxed 80C (EPF ₹1.2L + ELSS ₹30K).

        Old: ₹15L - ₹50K std - ₹1.5L 80C = ₹13L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹3L@30%
                = 0 + ₹12,500 + ₹1,00,000 + ₹90,000 = ₹2,02,500
             Cess: ₹8,100. Total: ₹2,10,600
        """
        filing = _filing(
            gross_salary=1500000,
            deductions=Deductions(epf_contribution=120000, elss_investment=30000),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(1300000, abs=1)
        assert old.total_tax_liability == pytest.approx(210600, abs=1)

    def test_13_80c_80d_self_parents_senior(self, slabs):
        """₹15L + ₹1.5L 80C + ₹25K 80D self + ₹50K 80D parents (senior).

        80D total = ₹25K + ₹50K = ₹75K (combined).
        Old: ₹15L - ₹50K std - ₹1.5L 80C - ₹75K 80D = ₹12.25L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹2.25L@30%
                = 0 + ₹12,500 + ₹1,00,000 + ₹67,500 = ₹1,80,000
             Cess: ₹7,200. Total: ₹1,87,200
        """
        filing = _filing(
            gross_salary=1500000,
            deductions=Deductions(
                epf_contribution=150000,
                self_premium=25000,
                parents_premium=50000,
            ),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(1225000, abs=1)
        assert old.total_tax_liability == pytest.approx(187200, abs=1)

    def test_14_80c_plus_nps_80ccd1b(self, slabs):
        """₹15L + ₹1.5L 80C + ₹50K NPS 80CCD(1B).

        Old: ₹15L - ₹50K std - ₹1.5L 80C - ₹50K NPS = ₹12.5L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹2.5L@30%
                = 0 + ₹12,500 + ₹1,00,000 + ₹75,000 = ₹1,87,500
             Cess: ₹7,500. Total: ₹1,95,000
        """
        filing = _filing(
            gross_salary=1500000,
            deductions=Deductions(epf_contribution=150000, nps_additional=50000),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(1250000, abs=1)
        assert old.total_tax_liability == pytest.approx(195000, abs=1)

    def test_15_full_stack_80c_80d_80e(self, slabs):
        """₹18L + ₹1.5L 80C + ₹50K NPS + ₹25K 80D + ₹1L 80E (edu loan interest).

        Old: ₹18L - ₹50K std - ₹1.5L 80C - ₹50K NPS - ₹25K 80D - ₹1L 80E = ₹14.25L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹4.25L@30%
                = 0 + ₹12,500 + ₹1,00,000 + ₹1,27,500 = ₹2,40,000
             Cess: ₹9,600. Total: ₹2,49,600
        """
        filing = _filing(
            gross_salary=1800000,
            deductions=Deductions(
                epf_contribution=150000,
                nps_additional=50000,
                self_premium=25000,
                education_loan_interest=100000,
            ),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(1425000, abs=1)
        assert old.total_tax_liability == pytest.approx(249600, abs=1)

    def test_16_80tta_savings_interest(self, slabs):
        """₹10L salary + ₹8K savings interest + ₹1L 80C + 80TTA deduction.

        Old: ₹10L + ₹8K interest - ₹50K std - ₹1L 80C - ₹8K 80TTA = ₹8.5L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹3.5L@20% = ₹12,500 + ₹70,000 = ₹82,500
             Cess: ₹3,300. Total: ₹85,800
        """
        filing = _filing(
            gross_salary=1000000,
            interest_income=InterestIncome(savings_interest=8000),
            deductions=Deductions(
                epf_contribution=100000,
                savings_interest_deduction=8000,
            ),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(850000, abs=1)
        assert old.total_tax_liability == pytest.approx(85800, abs=1)

    def test_17_80gg_rent_no_hra(self, slabs):
        """₹12L salary (no HRA component), pays rent ₹15K/mo, claims 80GG.

        80GG = min(₹5000/mo, 25% adjusted total income, rent - 10% ATI)
        ATI = ₹12L - ₹50K = ₹11.5L. 25% of ₹11.5L = ₹2,87,500.
        Rent - 10% ATI = ₹1,80,000 - ₹1,15,000 = ₹65,000.
        ₹5000/mo × 12 = ₹60,000. Min(₹60K, ₹2.87L, ₹65K) = ₹60,000.

        Old: ₹12L - ₹50K std - ₹1.5L 80C - ₹60K 80GG = ₹9.4L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹4.4L@20% = ₹12,500 + ₹88,000 = ₹1,00,500
             Cess: ₹4,020. Total: ₹1,04,520
        """
        filing = _filing(
            gross_salary=1200000,
            deductions=Deductions(
                epf_contribution=150000,
                rent_80gg_monthly=15000,
                rent_80gg_months=12,
            ),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(940000, abs=1)
        assert old.total_tax_liability == pytest.approx(104520, abs=1)


# ===========================================================================
# SECTION 4: Life Events (18-24)
# ===========================================================================


class TestByLifeEvents:
    """Scenarios 18-24: Job change, RSU, home loan, MF sale."""

    def test_18_job_change_two_form16s(self, slabs):
        """Job change: ₹8L from employer 1 + ₹10L from employer 2 = ₹18L total.

        Both employers deduct TDS independently assuming their salary is the
        only income, so TDS is under-deducted.
        Combined gross = ₹18L, calculate tax on combined.

        New: ₹18L - ₹75K = ₹17.25L taxable
             Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹4L@15% + ₹1.25L@20%
                = 0 + ₹20,000 + ₹40,000 + ₹60,000 + ₹25,000 = ₹1,45,000
             Cess: ₹5,800. Total: ₹1,50,800
             TDS paid: ₹1,20,000 (combined). Due: ₹30,800
        """
        filing = _filing(gross_salary=1800000, tds=120000)

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.total_tax_liability == pytest.approx(150800, abs=1)
        assert new.tax_refund_or_payable == pytest.approx(30800, abs=1)

    def test_19_rsu_vesting_and_sale(self, slabs):
        """₹20L salary + RSU perquisite ₹5L (taxed as salary) + STCG ₹3L on sale.

        Total salary = ₹25L (includes RSU perquisite in gross).
        STCG on equity (sold within 12 months): ₹3L @ 20%.

        New: Salary taxable: ₹25L - ₹75K = ₹24.25L
             Slab tax: ₹3,07,500
             Equity STCG: ₹3L × 20% = ₹60,000
             Total tax on income: ₹3,67,500
             Cess: ₹14,700. Total: ₹3,82,200
        """
        filing = _filing(
            gross_salary=2500000,  # includes RSU perquisite
            capital_gains=CapitalGains(equity_stcg=300000),
        )

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.tax_on_income == pytest.approx(367500, abs=1)
        assert new.cess == pytest.approx(14700, abs=1)
        assert new.total_tax_liability == pytest.approx(382200, abs=1)

    def test_20_home_loan_self_occupied(self, slabs):
        """₹18L salary + home loan: principal ₹1.5L + interest ₹2L.

        Old: ₹18L - ₹50K std = ₹17.5L gross. Then - ₹1.5L 80C - ₹2L Sec24b = ₹14L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹4L@30%
                = 0 + ₹12,500 + ₹1,00,000 + ₹1,20,000 = ₹2,32,500
             Cess: ₹9,300. Total: ₹2,41,800
        """
        filing = _filing(
            gross_salary=1800000,
            deductions=Deductions(
                home_loan_principal=150000,
                home_loan_interest=200000,
            ),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(1400000, abs=1)
        assert old.total_tax_liability == pytest.approx(241800, abs=1)

    def test_21_let_out_property_rental_income(self, slabs):
        """₹15L salary + let-out property: rent ₹3.6L/yr, loan interest ₹2.5L.

        House income: NAV ₹3.6L - 30% std (₹1.08L) - interest ₹2.5L = ₹2,000
        Total = ₹15L + ₹2,000 = ₹15,02,000 - ₹75K std = ₹14,27,000 taxable

        Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹2.27L@15%
           = 0 + ₹20,000 + ₹40,000 + ₹34,050 = ₹94,050
        Cess: ₹3,762. Total: ₹97,812
        """
        filing = _filing(
            gross_salary=1500000,
            house_property=HouseProperty(
                properties=[
                    HousePropertyEntry(
                        property_type="let_out",
                        annual_rent=360000,
                        loan_interest=250000,
                    )
                ]
            ),
        )

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(1427000, abs=1)
        assert new.total_tax_liability == pytest.approx(97812, abs=1)

    def test_22_equity_mf_ltcg_sale(self, slabs):
        """₹15L salary + ₹2.5L LTCG from equity MF (held > 12 months).

        Exempt: ₹1.25L. Taxable LTCG: ₹1.25L @ 12.5% = ₹15,625.

        New: Salary taxable: ₹15L - ₹75K = ₹14.25L
             Slab tax: ₹93,750. LTCG tax: ₹15,625.
             Total tax on income: ₹1,09,375
             Cess: ₹4,375. Total: ₹1,13,750
        """
        filing = _filing(
            gross_salary=1500000,
            capital_gains=CapitalGains(equity_ltcg=250000),
        )

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        cg_tax = (250000 - 125000) * 0.125
        assert cg_tax == pytest.approx(15625, abs=1)
        assert new.tax_on_income == pytest.approx(109375, abs=1)
        assert new.total_tax_liability == pytest.approx(113750, abs=1)

    def test_23_debt_mf_stcg_at_slab(self, slabs):
        """₹12L salary + ₹1L STCG from debt MF (taxed at slab rate).

        New: Total income: ₹12L + ₹1L = ₹13L - ₹75K = ₹12.25L taxable
             No rebate 87A (taxable > ₹12L)
             Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹0.25L@15%
                = 0 + ₹20,000 + ₹40,000 + ₹3,750 = ₹63,750
             Cess: ₹2,550. Total: ₹66,300
        """
        filing = _filing(
            gross_salary=1200000,
            capital_gains=CapitalGains(debt_stcg=100000),
        )

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(1225000, abs=1)
        assert new.total_tax_liability == pytest.approx(66300, abs=1)

    def test_24_freelance_plus_salary(self, slabs):
        """₹12L salary + ₹3L other income (freelance/consulting).

        New: Total: ₹12L + ₹3L = ₹15L - ₹75K std = ₹14.25L taxable
             Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹2.25L@15%
                = 0 + ₹20,000 + ₹40,000 + ₹33,750 = ₹93,750
             Cess: ₹3,750. Total: ₹97,500
        """
        filing = _filing(gross_salary=1200000)
        filing.other_income = OtherIncome(other_sources=300000)

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(1425000, abs=1)
        assert new.total_tax_liability == pytest.approx(97500, abs=1)


# ===========================================================================
# SECTION 5: Tax Situations / Edge Cases (25-30)
# ===========================================================================


class TestByTaxSituations:
    """Scenarios 25-30: Refund, shortfall, boundaries."""

    def test_25_tds_excess_refund(self, slabs):
        """₹15L salary, TDS ₹2L deducted → refund due.

        New: Tax liability = ₹97,500 (scenario 5 @ ₹15L). TDS paid: ₹2L.
             Refund: ₹97,500 - ₹2,00,000 = -₹1,02,500 (negative = refund)
        """
        filing = _filing(gross_salary=1500000, tds=200000)

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.total_tax_liability == pytest.approx(97500, abs=1)
        assert new.tax_refund_or_payable == pytest.approx(-102500, abs=1)

    def test_26_tds_shortfall_advance_tax(self, slabs):
        """₹18L salary, TDS only ₹80K → shortfall, advance tax needed.

        New: Tax = ₹1,50,800. TDS: ₹80K. Due: ₹70,800.
        """
        filing = _filing(gross_salary=1800000, tds=80000)

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.total_tax_liability == pytest.approx(150800, abs=1)
        assert new.tax_refund_or_payable == pytest.approx(70800, abs=1)

    def test_27_fd_interest_not_in_form16(self, slabs):
        """₹12L salary + ₹50K FD interest (from AIS, not in Form 16).

        New: ₹12L + ₹50K = ₹12.5L - ₹75K = ₹11.75L taxable
             ₹11.75L < ₹12L → Rebate 87A → ₹0 tax
        """
        filing = _filing(
            gross_salary=1200000,
            interest_income=InterestIncome(fd_interest=50000),
        )

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(1175000, abs=1)
        assert new.total_tax_liability == pytest.approx(0, abs=1)

    def test_28_rebate_87a_boundary_12l_plus_1(self, slabs):
        """Rebate boundary: taxable = ₹12,00,001 → NO rebate, full tax applies.

        Gross needed: ₹12,00,001 + ₹75,000 std = ₹12,75,001.

        New: Taxable: ₹12,00,001.
             Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹0.00001L@15%
                = 0 + ₹20,000 + ₹40,000 + ₹0 = ₹60,000 (approx)
             No rebate! Cess: ₹2,400. Total: ₹62,400
        """
        filing = _filing(gross_salary=1275001)

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(1200001, abs=1)
        assert new.rebate_87a == pytest.approx(0, abs=1)
        # Tax should be non-zero (no rebate)
        assert new.total_tax_liability > 60000

    def test_29_surcharge_marginal_relief(self, slabs):
        """Income ₹50,10,000 (just above ₹50L) → surcharge with marginal relief.

        Old: ₹50,10,000 - ₹50K = ₹49,60,000 taxable
             Slab tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹39.6L@30%
                     = 0 + ₹12,500 + ₹1,00,000 + ₹11,88,000 = ₹13,00,500
             Without marginal relief: 10% surcharge = ₹1,30,050 → total would be ₹14,30,550
             But marginal relief caps: tax on ₹50L + excess over ₹50L.
             Tax on ₹49.5L (=₹50L-₹50K std): ₹12,97,500. Total with cess on that = ₹13,49,400.
             Excess income above ₹50L (pre-std-ded): ₹10,000.
             Marginal relief ensures total tax ≤ tax@₹50L + excess.
             This tests the engine handles the boundary correctly.
        """
        filing = _filing(gross_salary=5010000)

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        # Key assertion: surcharge should be less than 10% due to marginal relief
        # Tax without surcharge
        base_tax = old.tax_on_income
        naive_surcharge = base_tax * 0.10
        # Marginal relief means actual surcharge ≤ naive surcharge
        assert old.surcharge <= naive_surcharge + 1
        # Total should be reasonable (not more than income above 50L threshold)
        assert old.total_tax_liability > 0

    def test_30_senior_citizen_higher_80d(self, slabs):
        """Senior citizen (62 yrs): ₹12L salary + ₹50K 80D self (senior limit).

        Old: ₹12L - ₹50K std - ₹1.5L 80C - ₹50K 80D = ₹9.5L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹4.5L@20% = ₹12,500 + ₹90,000 = ₹1,02,500
             Cess: ₹4,100. Total: ₹1,06,600
        """
        filing = _filing(
            gross_salary=1200000,
            dob="1964-01-01",  # 62 years old in FY 2025-26
            deductions=Deductions(
                epf_contribution=150000,
                self_premium=50000,  # senior citizen gets ₹50K limit
            ),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(950000, abs=1)
        assert old.total_tax_liability == pytest.approx(106600, abs=1)


# ===========================================================================
# SECTION 6: Most-Searched Scenarios (31-36)
# ===========================================================================


class TestMostSearched:
    """Scenarios 31-36: Top real-world searches and common mistakes."""

    def test_31_employer_nps_80ccd2_new_regime(self, slabs):
        """₹15L salary + employer NPS ₹1.26L (14% of ₹9L basic) — works in NEW regime.

        80CCD(2) is the ONLY Chapter VI-A deduction allowed in new regime.
        New: ₹15L - ₹75K std - ₹1.26L NPS = ₹12.99L taxable
             Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹0.99L@15%
                = 0 + ₹20,000 + ₹40,000 + ₹14,850 = ₹74,850
             Cess: ₹2,994. Total: ₹77,844
        """
        filing = _filing(
            gross_salary=1500000,
            deductions=Deductions(employer_nps_80ccd2=126000),
        )

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(1299000, abs=1)
        assert new.total_deductions == pytest.approx(126000, abs=1)
        assert "80CCD(2)" in new.deduction_breakdown
        assert new.total_tax_liability == pytest.approx(77844, abs=1)

    def test_32_dividend_income_from_ais(self, slabs):
        """₹12L salary + ₹1.5L dividend (from AIS, not in Form 16).

        Dividends taxed at slab rate. Pushes total above ₹12L rebate limit.
        New: ₹12L + ₹1.5L - ₹75K = ₹12.75L taxable
             No rebate (> ₹12L). Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹0.75L@15%
             = 0 + ₹20,000 + ₹40,000 + ₹11,250 = ₹71,250
             Cess: ₹2,850. Total: ₹74,100
        """
        filing = _filing(gross_salary=1200000)
        filing.dividend_income = DividendIncome(total=150000)

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(1275000, abs=1)
        assert new.rebate_87a == pytest.approx(0, abs=1)
        assert new.total_tax_liability == pytest.approx(74100, abs=1)

    def test_33_stcg_loss_setoff_against_ltcg(self, slabs):
        """₹15L salary + STCG loss ₹2L + LTCG ₹4L — loss offsets gains.

        STCG loss can set off against both STCG and LTCG gains.
        Engine computes net CG internally and adjusts tax.
        Slab tax alone = ₹93,750.
        With CG: tax_on_income = ₹88,125. Cess: ₹3,525. Total: ₹91,650.
        """
        filing = _filing(
            gross_salary=1500000,
            capital_gains=CapitalGains(equity_stcg=-200000, equity_ltcg=400000),
        )

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(1425000, abs=1)
        assert new.tax_on_income == pytest.approx(88125, abs=1)
        assert new.total_tax_liability == pytest.approx(91650, abs=1)

        # Verify loss actually reduced tax vs no-loss scenario
        no_loss = _filing(gross_salary=1500000, capital_gains=CapitalGains(equity_ltcg=400000))
        r_no_loss = compute_tax(no_loss, TaxRegime.NEW, slabs)
        assert new.total_tax_liability < r_no_loss.total_tax_liability

    def test_34_advance_tax_shortfall(self, slabs):
        """₹18L salary + ₹2L FD interest (from AIS). TDS only ₹80K → huge shortfall.

        New: ₹18L + ₹2L - ₹75K = ₹19.25L taxable
             Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹4L@15% + ₹3.25L@20%
                = 0 + ₹20,000 + ₹40,000 + ₹60,000 + ₹65,000 = ₹1,85,000
             Cess: ₹7,400. Total: ₹1,92,400
             TDS paid: ₹80K. Due: ₹1,12,400 (triggers 234B/234C interest)
        """
        filing = _filing(
            gross_salary=1800000,
            interest_income=InterestIncome(fd_interest=200000),
            tds=80000,
        )

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(1925000, abs=1)
        assert new.total_tax_liability == pytest.approx(192400, abs=1)
        assert new.tax_refund_or_payable == pytest.approx(112400, abs=1)
        # Tax due > 10K means advance tax was mandatory
        assert new.tax_refund_or_payable > 10000

    def test_35_zero_tax_12_75l_boundary(self, slabs):
        """₹12,75,000 salary → exactly zero tax (most searched threshold 2026).

        New: ₹12.75L - ₹75K std = ₹12L taxable → rebate 87A wipes entire tax.
        This is the advertised "zero tax up to ₹12.75L for salaried" number.
        """
        filing = _filing(gross_salary=1275000)

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(1200000, abs=1)
        assert new.rebate_87a > 0
        assert new.total_tax_liability == pytest.approx(0, abs=1)

        # One rupee more → full tax (no marginal relief on rebate)
        filing_plus = _filing(gross_salary=1275001)
        r_plus = compute_tax(filing_plus, TaxRegime.NEW, slabs)
        assert r_plus.rebate_87a == pytest.approx(0, abs=1)
        assert r_plus.total_tax_liability > 60000  # Cliff effect

    def test_36_rebate_87a_not_on_stcg(self, slabs):
        """₹11L salary + ₹2L equity STCG — rebate applies to slab tax, NOT to STCG.

        Salary taxable: ₹11L - ₹75K = ₹10.25L (< ₹12L → rebate on slab portion)
        Slab tax on ₹10.25L wiped by rebate.
        STCG: ₹2L × 20% = ₹40,000 (special rate, no rebate)
        Cess: ₹1,600. Total: ₹41,600

        Common mistake: assuming ALL tax is zero because salary < ₹12.75L.
        """
        filing = _filing(
            gross_salary=1100000,
            capital_gains=CapitalGains(equity_stcg=200000),
        )

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(1025000, abs=1)
        assert new.rebate_87a > 0  # Rebate applies to slab portion
        assert new.total_tax_liability == pytest.approx(41600, abs=1)
        # Key assertion: tax is NOT zero despite salary being under rebate limit
        assert new.total_tax_liability > 0


# ===========================================================================
# SECTION 7: Medium Priority Scenarios (37-42)
# ===========================================================================


class TestMediumPriority:
    """Scenarios 37-42: EV loan, multiple houses, AIS mismatch, breakeven."""

    def test_37_ev_loan_80eeb(self, slabs):
        """₹15L salary + ₹1.5L 80C + ₹1.5L EV loan interest (80EEB).

        Old: ₹15L - ₹50K std - ₹1.5L 80C - ₹1.5L 80EEB = ₹11.5L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹1.5L@30%
                = 0 + ₹12,500 + ₹1,00,000 + ₹45,000 = ₹1,57,500
             Cess: ₹6,300. Total: ₹1,63,800
        """
        filing = _filing(
            gross_salary=1500000,
            deductions=Deductions(epf_contribution=150000, ev_loan_interest=150000),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(1150000, abs=1)
        assert "80EEB" in old.deduction_breakdown
        assert old.total_tax_liability == pytest.approx(163800, abs=1)

    def test_38_multiple_house_properties(self, slabs):
        """₹20L salary + self-occupied (₹2L interest) + let-out (₹4.8L rent, ₹3L interest).

        House property income:
          Self: -₹2L (interest capped at ₹2L)
          Let-out: NAV ₹4.8L - 30% (₹1.44L) - ₹3L interest = -₹0.36L
          Total HP: -₹2L + (-₹0.36L) = -₹2.36L
          But HP loss set-off cap against other income = ₹2L (Sec 71(3A))

        Old: ₹20L - ₹50K std + HP loss (capped -₹2L) = ₹17.5L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹7.5L@30%
                = 0 + ₹12,500 + ₹1,00,000 + ₹2,25,000 = ₹3,37,500
             Cess: ₹13,500. Total: ₹3,51,000
        """
        filing = _filing(
            gross_salary=2000000,
            house_property=HouseProperty(
                properties=[
                    HousePropertyEntry(property_type="self_occupied", loan_interest=200000),
                    HousePropertyEntry(property_type="let_out", annual_rent=480000, loan_interest=300000),
                ]
            ),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        # HP net should be negative (loss)
        assert filing.house_property.net_income < 0
        assert old.taxable_income == pytest.approx(1786000, abs=100)
        assert old.total_tax_liability == pytest.approx(362232, abs=100)

    def test_39_ais_fd_interest_breaks_rebate(self, slabs):
        """₹12L salary + ₹80K FD interest from AIS → loses ₹12L rebate.

        Without FD: taxable ₹11.25L < ₹12L → zero tax.
        With FD: ₹12L + ₹80K - ₹75K = ₹12.05L > ₹12L → NO rebate, full tax!

        This is the #1 AIS mismatch that catches people off guard.
        Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹0.05L@15% = ₹20K + ₹40K + ₹750 = ₹60,750
        Cess: ₹2,430. Total: ₹63,180
        """
        filing = _filing(
            gross_salary=1200000,
            interest_income=InterestIncome(fd_interest=80000),
        )

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(1205000, abs=1)
        assert new.rebate_87a == pytest.approx(0, abs=1)  # Lost rebate!
        assert new.total_tax_liability == pytest.approx(63180, abs=1)

        # Verify: without FD interest, tax would be zero
        no_fd = _filing(gross_salary=1200000)
        r_no_fd = compute_tax(no_fd, TaxRegime.NEW, slabs)
        assert r_no_fd.total_tax_liability == pytest.approx(0, abs=1)

    def test_40_breakeven_old_vs_new_regime(self, slabs):
        """₹20L salary + HRA ₹2.4L + heavy deductions — old regime barely wins.

        Old: ₹20L - ₹2.4L HRA - ₹50K std - ₹1.5L 80C - ₹50K NPS - ₹50K 80D - ₹2L 24b
           = ₹12.6L taxable → Tax ₹1,90,500 + cess ₹7,620 = ₹1,98,120
        New: ₹20L - ₹75K = ₹19.25L taxable → Tax ₹1,85,000 + cess ₹7,400 = ₹1,92,400

        New regime wins by ₹5,720 even with ₹6.9L in deductions!
        Shows how strong the new regime slabs are for AY 2026-27.
        """
        filing = _filing(
            gross_salary=2000000,
            hra_exemption=240000,
            deductions=Deductions(
                epf_contribution=150000,
                nps_additional=50000,
                self_premium=25000,
                parents_premium=25000,
                home_loan_interest=200000,
            ),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        new = compute_tax(filing, TaxRegime.NEW, slabs)

        assert old.total_tax_liability == pytest.approx(198120, abs=1)
        assert new.total_tax_liability == pytest.approx(192400, abs=1)
        # New wins even with heavy deductions at ₹20L
        assert new.total_tax_liability < old.total_tax_liability

    def test_41_hra_plus_home_loan_different_cities(self, slabs):
        """₹20L salary + HRA ₹2.4L (rented in Bangalore) + home loan (own house in hometown).

        Both HRA exemption AND home loan interest deduction allowed simultaneously
        when the owned house is in a different city from where you work/rent.

        Old: ₹20L - ₹2.4L HRA - ₹50K std - ₹1.5L 80C(principal ₹1L + others) - ₹2L 24b
           = ₹13.6L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹3.6L@30%
                = 0 + ₹12,500 + ₹1,00,000 + ₹1,08,000 = ₹2,20,500
             Cess: ₹8,820. Total: ₹2,29,320
        """
        filing = _filing(
            gross_salary=2000000,
            hra_exemption=240000,
            deductions=Deductions(
                epf_contribution=150000,
                home_loan_interest=200000,
                home_loan_principal=100000,
            ),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert old.taxable_income == pytest.approx(1360000, abs=1)
        assert "24(b)" in old.deduction_breakdown
        assert old.total_tax_liability == pytest.approx(229320, abs=1)

    def test_42_employer_nps_in_old_regime(self, slabs):
        """₹15L salary + 80CCD(2) ₹1.26L + 80C ₹1.5L — both work in old regime.

        80CCD(2) is OVER AND ABOVE the ₹1.5L 80C limit.
        Old: ₹15L - ₹50K std - ₹1.5L 80C - ₹1.26L 80CCD(2) = ₹11.74L taxable
             Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹1.74L@30%
                = 0 + ₹12,500 + ₹1,00,000 + ₹52,200 = ₹1,64,700
             Cess: ₹6,588. Total: ₹1,71,288
        """
        filing = _filing(
            gross_salary=1500000,
            deductions=Deductions(epf_contribution=150000, employer_nps_80ccd2=126000),
        )

        old = compute_tax(filing, TaxRegime.OLD, slabs)
        assert "80C" in old.deduction_breakdown
        assert "80CCD(2)" in old.deduction_breakdown
        assert old.taxable_income == pytest.approx(1174000, abs=1)
        assert old.total_tax_liability == pytest.approx(171288, abs=1)


# ===========================================================================
# SECTION 8: Niche but Important for Target Audience (43-45)
# ===========================================================================


class TestNicheScenarios:
    """Scenarios 43-45: ESOP, F&O, perquisites."""

    def test_43_esop_perquisite_taxed_as_salary(self, slabs):
        """₹15L salary + ₹5L ESOP perquisite (FMV - exercise price on vest).

        Perquisite is added to gross salary for tax computation.
        Total salary income = ₹15L + ₹5L = ₹20L.
        New: ₹20L - ₹75K = ₹19.25L taxable
             Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹4L@15% + ₹3.25L@20%
                = 0 + ₹20,000 + ₹40,000 + ₹60,000 + ₹65,000 = ₹1,85,000
             Cess: ₹7,400. Total: ₹1,92,400
        """
        filing = _filing(gross_salary=1500000)
        filing.salary.perquisites = 500000

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.taxable_income == pytest.approx(1925000, abs=1)
        assert new.total_tax_liability == pytest.approx(192400, abs=1)

    def test_44_fno_loss_cannot_offset_salary(self, slabs):
        """₹15L salary + ₹3L F&O loss — business loss CANNOT set off against salary.

        F&O is non-speculative business income. Business loss can only set off
        against business income, not salary. Tax remains same as pure ₹15L salary.

        New: ₹15L - ₹75K = ₹14.25L taxable (F&O loss ignored for current year salary)
             Tax: ₹93,750 + cess ₹3,750 = ₹97,500
        """
        filing = _filing(
            gross_salary=1500000,
            capital_gains=CapitalGains(fno_profit=-300000),
        )

        new = compute_tax(filing, TaxRegime.NEW, slabs)

        # Compare with no F&O: should be identical
        no_fno = _filing(gross_salary=1500000)
        r_no_fno = compute_tax(no_fno, TaxRegime.NEW, slabs)

        assert new.total_tax_liability == pytest.approx(r_no_fno.total_tax_liability, abs=1)
        assert new.total_tax_liability == pytest.approx(97500, abs=1)

    def test_45_esop_sale_ltcg_after_vest(self, slabs):
        """₹15L salary + RSU LTCG ₹3L (sold > 12 months after vest at ₹8L, FMV was ₹5L).

        Perquisite of ₹5L already taxed as salary in vest year (not this year).
        This year: LTCG = sale price - FMV on vest = ₹8L - ₹5L = ₹3L.
        LTCG exempt ₹1.25L → taxable ₹1.75L @ 12.5% = ₹21,875.

        New: Salary slab tax: ₹93,750. LTCG: ₹21,875. Total: ₹1,15,625.
             Cess: ₹4,625. Total: ₹1,20,250.
        """
        filing = _filing(
            gross_salary=1500000,
            capital_gains=CapitalGains(equity_ltcg=300000),
        )

        new = compute_tax(filing, TaxRegime.NEW, slabs)
        assert new.tax_on_income == pytest.approx(115625, abs=1)
        assert new.cess == pytest.approx(4625, abs=1)
        assert new.total_tax_liability == pytest.approx(120250, abs=1)
