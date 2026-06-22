"""Tests for ITR-2 JSON builder."""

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
    OtherIncome,
    SalaryIncome,
    TaxFiling,
    TaxRegime,
    WinningsIncome,
)
from finagent.tax.engine.itr2_builder import build_itr2_json
from finagent.tax.regime_optimizer import compare_regimes


def _make_comprehensive_filing() -> TaxFiling:
    """Create a filing with all income types for ITR-2 testing."""
    filing = TaxFiling(user_id=1, assessment_year="2026-27")

    filing.salary = SalaryIncome(
        employer_name="BigTech India Pvt Ltd",
        employer_tan="BLRT12345F",
        gross_salary=2500000,
        perquisites=50000,
        hra_exemption=180000,
        lta_exemption=30000,
        standard_deduction=50000,
        professional_tax=2500,
        tds_deducted=420000,
    )

    filing.interest_income = InterestIncome(
        savings_interest=18000,
        fd_interest=85000,
        p2p_interest=25000,
        refund_interest=3500,
    )

    filing.dividend_income = DividendIncome(total=45000)
    filing.winnings_income = WinningsIncome(total=100000)
    filing.crypto_income = CryptoIncome(sale_value=500000, cost_of_acquisition=200000)
    filing.freelance_income = FreelanceIncome(gross_receipts=600000, use_presumptive=True)

    filing.capital_gains = CapitalGains(
        equity_stcg=75000,
        equity_ltcg=250000,
        mf_stcg=30000,
        mf_ltcg=80000,
        debt_stcg=25000,
        fno_profit=150000,
        fno_turnover=8000000,
        rsu_sale=800000,
        rsu_cost=500000,
        rsu_is_ltcg=True,
        property_ltcg=3500000,
        property_sale=12000000,
        property_cost=8500000,
        gold_sale=400000,
        gold_cost=250000,
        gold_year="2020",
    )

    filing.house_property = HouseProperty(
        properties=[
            HousePropertyEntry(
                property_type="self_occupied",
                address="Flat 302, Green Valley, Bangalore",
                loan_interest=240000,
            ),
            HousePropertyEntry(
                property_type="let_out",
                address="Unit 5B, Park Towers, Mumbai",
                tenant="Rajesh Kumar",
                tenant_pan="ABCPK1234L",
                annual_rent=480000,
                municipal_tax=25000,
                loan_interest=180000,
            ),
        ]
    )

    filing.other_income = OtherIncome(other_sources=20000)

    filing.deductions = Deductions(
        epf_contribution=96000,
        ppf_contribution=50000,
        life_insurance=15000,
        tuition_fees=40000,
        nps_additional=50000,
        employer_nps_80ccd2=125000,
        self_premium=25000,
        parents_premium=50000,
        preventive_health=5000,
        education_loan_interest=45000,
        ev_loan_interest=80000,
        donations_100_pct=10000,
        donations_50_pct=20000,
        disability_dependent=75000,
        specified_disease=40000,
        savings_interest_deduction=10000,
        home_loan_interest=200000,
    )

    filing.tds_salary = 420000
    filing.tds_non_salary = 35000
    filing.tcs = 5000
    filing.advance_tax_paid = 200000

    return filing


class TestITR2BuilderStructure:
    """Test that ITR-2 JSON has the correct structure."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_builds_without_error(self, filing):
        """Should build ITR-2 JSON without raising."""
        result = build_itr2_json(filing)
        assert result is not None
        assert "ITR" in result
        assert "ITR2" in result["ITR"]

    def test_has_all_schedules(self, filing):
        """ITR-2 should contain all required schedules."""
        itr2 = build_itr2_json(filing)["ITR"]["ITR2"]

        required_keys = [
            "CreationInfo",
            "Form_ITR2",
            "PartA_GEN1",
            "ScheduleS",
            "ScheduleHP",
            "ScheduleCGFor23",
            "Schedule112A",
            "ScheduleOS",
            "ScheduleBP",
            "ScheduleVDA",
            "ScheduleVIA",
            "PartB_TI",
            "PartB_TTI",
            "ScheduleTDS",
            "ScheduleIT",
            "Verification",
        ]
        for key in required_keys:
            assert key in itr2, f"Missing schedule: {key}"

    def test_creation_info(self, filing):
        """CreationInfo should have software version."""
        ci = build_itr2_json(filing)["ITR"]["ITR2"]["CreationInfo"]
        assert ci["SWVersionNo"] == "1.0"
        assert "JSONCreationDate" in ci

    def test_form_header(self, filing):
        """Form_ITR2 should identify ITR-2 AY 2026."""
        form = build_itr2_json(filing)["ITR"]["ITR2"]["Form_ITR2"]
        assert form["FormName"] == "ITR-2"
        assert form["AssessmentYear"] == "2026"


class TestScheduleS:
    """Test salary schedule."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_salary_income_computed(self, filing):
        """ScheduleS should show salary income after deductions."""
        ss = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleS"]
        assert ss["Salaries"]["GrossSalary"] > 0
        assert ss["IncomeFromSalary"] > 0
        assert ss["IncomeFromSalary"] < ss["Salaries"]["GrossSalary"]


class TestScheduleHP:
    """Test house property schedule."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_multiple_properties(self, filing):
        """Should list both properties."""
        hp = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleHP"]
        assert len(hp["PropertyDetails"]) == 2

    def test_self_occupied_loss(self, filing):
        """Self-occupied property should show negative income (loss from interest)."""
        hp = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleHP"]
        self_occ = hp["PropertyDetails"][0]
        assert self_occ["IfLetOut"] == "S"
        assert self_occ["IncomeOfHP"] < 0

    def test_let_out_income(self, filing):
        """Let-out property should show positive income."""
        hp = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleHP"]
        let_out = hp["PropertyDetails"][1]
        assert let_out["IfLetOut"] == "L"
        assert let_out["AnnualLetableValue"] == 480000


class TestScheduleCG:
    """Test capital gains schedule."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_stcg_computed(self, filing):
        """Should have STCG under 111A and at slab rate."""
        cg = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleCGFor23"]
        stcg = cg["ShortTermCapGainFor23"]
        assert stcg["STCGOn111A"]["CapitalGain"] > 0
        assert stcg["TotalSTCG"] > 0

    def test_ltcg_computed(self, filing):
        """Should have LTCG under 112A and 112."""
        cg = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleCGFor23"]
        ltcg = cg["LongTermCapGainFor23"]
        assert ltcg["LTCGOn112A"]["LTCGTaxable"] > 0
        assert ltcg["LTCGOn112"]["PropertyLTCG"] == 3500000
        assert ltcg["LTCGOn112"]["GoldLTCG"] > 0

    def test_equity_ltcg_exemption_applied(self, filing):
        """Equity LTCG should have ₹1.25L exemption."""
        cg = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleCGFor23"]
        ltcg_112a = cg["LongTermCapGainFor23"]["LTCGOn112A"]
        assert ltcg_112a["ExemptionUs112A"] == 125000


class TestScheduleVDA:
    """Test crypto/VDA schedule."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_crypto_income(self, filing):
        """Should report crypto gain and 30% tax."""
        vda = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleVDA"]
        assert vda["TotalVDAIncome"] == 300000  # 500000 - 200000
        assert vda["TaxOnVDA"] == 90000  # 300000 * 0.30

    def test_crypto_details(self, filing):
        """Should have transaction details."""
        vda = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleVDA"]
        assert len(vda["ScheduleVDADtls"]) == 1
        assert vda["ScheduleVDADtls"][0]["ConsiderationReceived"] == 500000
        assert vda["ScheduleVDADtls"][0]["CostOfAcquisition"] == 200000


class TestScheduleBP:
    """Test business/professional income schedule."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_fno_included(self, filing):
        """F&O profit should appear in ScheduleBP."""
        bp = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleBP"]
        assert bp["ProfitFromFnO"]["NetProfit"] == 150000
        assert bp["ProfitFromFnO"]["Turnover"] == 8000000

    def test_freelance_44ada(self, filing):
        """Freelance under 44ADA should appear."""
        bp = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleBP"]
        assert len(bp["NatOfBus44ADA"]) == 1
        assert bp["NatOfBus44ADA"][0]["GrossReceipts"] == 600000
        assert bp["NatOfBus44ADA"][0]["ProfitUs44ADA"] == 300000

    def test_no_audit_for_low_turnover(self, filing):
        """₹80L turnover should not require audit."""
        bp = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleBP"]
        assert bp["AuditRequired44AB"] == "N"


class TestScheduleOS:
    """Test other sources schedule."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_interest_income(self, filing):
        """Should break down interest by type."""
        os = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleOS"]
        interest = os["IncOthThanOwnRaceHorse"]["InterestIncome"]
        assert interest["SavingsAccountInterest"] == 18000
        assert interest["FDRDInterest"] == 85000
        assert interest["P2PBondInterest"] == 25000

    def test_winnings_at_special_rate(self, filing):
        """Winnings should appear under 115BB."""
        os = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleOS"]
        assert os["IncChargbleUs115BB"] == 100000


class TestScheduleTDS:
    """Test TDS schedule."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_tds_salary(self, filing):
        """Should report salary TDS."""
        tds = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleTDS"]
        assert tds["TotalTDS1"] == 420000

    def test_tds_non_salary(self, filing):
        """Should report non-salary TDS."""
        tds = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleTDS"]
        assert tds["TotalTDS2"] == 35000

    def test_tcs(self, filing):
        """Should report TCS."""
        tds = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleTDS"]
        assert tds["TotalTCS"] == 5000


class TestPartBTTI:
    """Test tax computation output."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_tax_liability(self, filing):
        """Should compute total tax liability."""
        tti = build_itr2_json(filing)["ITR"]["ITR2"]["PartB_TTI"]
        comp = tti["ComputationOfTaxLiability"]
        assert comp["TaxPayableOnTI"] > 0
        assert comp["GrossTaxPayable"] > 0
        assert comp["NetTaxLiability"] > 0

    def test_taxes_paid(self, filing):
        """Should show taxes already paid."""
        tti = build_itr2_json(filing)["ITR"]["ITR2"]["PartB_TTI"]
        paid = tti["TaxPaid"]["TaxesPaid"]
        assert paid["TDS"] == 420000 + 35000
        assert paid["TCS"] == 5000
        assert paid["AdvanceTax"] == 200000

    def test_refund_or_payable(self, filing):
        """Should compute balance payable or refund."""
        tti = build_itr2_json(filing)["ITR"]["ITR2"]["PartB_TTI"]
        # Either refund or payable should be set, not both
        refund = tti["Refund"]["RefundDue"]
        payable = tti["TaxPaid"]["BalTaxPayable"]
        assert refund >= 0
        assert payable >= 0
        # Only one should be non-zero
        assert refund == 0 or payable == 0


class TestEdgeCases:
    """Edge cases for ITR-2 builder."""

    def test_no_computation_raises(self):
        """Should raise if computation not run."""
        filing = TaxFiling(user_id=1, assessment_year="2026-27")
        filing.salary = SalaryIncome(gross_salary=1000000)
        with pytest.raises(ValueError, match="Tax computation not available"):
            build_itr2_json(filing)

    def test_minimal_filing(self):
        """ITR-2 with just salary + one CG should work."""
        filing = TaxFiling(user_id=1, assessment_year="2026-27")
        filing.salary = SalaryIncome(gross_salary=1500000, tds_deducted=150000)
        filing.capital_gains = CapitalGains(equity_stcg=50000)
        filing = compare_regimes(filing)
        result = build_itr2_json(filing)
        assert "ITR2" in result["ITR"]

    def test_no_crypto_produces_empty_vda(self):
        """If no crypto, ScheduleVDA should be empty."""
        filing = TaxFiling(user_id=1, assessment_year="2026-27")
        filing.salary = SalaryIncome(gross_salary=1500000, tds_deducted=150000)
        filing.capital_gains = CapitalGains(equity_stcg=50000)
        filing = compare_regimes(filing)
        vda = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleVDA"]
        assert vda["TotalVDAIncome"] == 0
        assert len(vda["ScheduleVDADtls"]) == 0
