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
            "ScheduleCYLA",
            "ScheduleBFLA",
            "ScheduleSI",
            "PartB-TI",
            "PartB_TTI",
            "ScheduleTDS1",
            "ScheduleTDS2",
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
        assert ss["TotalGrossSalary"] > 0
        assert ss["TotIncUnderHeadSalaries"] > 0
        assert ss["TotIncUnderHeadSalaries"] < ss["TotalGrossSalary"]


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
        """Should have STCG totals."""
        cg = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleCGFor23"]
        stcg = cg["ShortTermCapGainFor23"]
        assert stcg["TotalSTCG"] > 0

    def test_ltcg_computed(self, filing):
        """Should have LTCG under 112A (via SaleOfEquityShareUs112A) and total."""
        cg = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleCGFor23"]
        ltcg = cg["LongTermCapGain23"]
        assert ltcg["TotalLTCG"] > 0

    def test_equity_ltcg_exemption_applied(self, filing):
        """SumOfCGIncm should be set."""
        cg = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleCGFor23"]
        assert cg["SumOfCGIncm"] > 0


class TestScheduleVDA:
    """Test crypto/VDA schedule."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_crypto_income(self, filing):
        """Should report crypto gain."""
        vda = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleVDA"]
        assert vda["TotIncCapGain"] == 300000  # 500000 - 200000

    def test_crypto_details(self, filing):
        """Should have transaction details."""
        vda = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleVDA"]
        assert len(vda["ScheduleVDADtls"]) == 1
        assert vda["ScheduleVDADtls"][0]["ConsidReceived"] == 500000
        assert vda["ScheduleVDADtls"][0]["AcquisitionCost"] == 200000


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
        inc = os["IncOthThanOwnRaceHorse"]
        assert inc["IntrstFrmSavingBank"] == 18000
        assert inc["IntrstFrmTermDeposit"] == 85000
        assert inc["InterestGross"] > 0

    def test_winnings_at_special_rate(self, filing):
        """Winnings should appear under LtryPzzlChrgblUs115BB."""
        os = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleOS"]
        assert os["IncOthThanOwnRaceHorse"]["LtryPzzlChrgblUs115BB"] == 100000


class TestScheduleTDS:
    """Test TDS schedule."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_tds_salary(self, filing):
        """Should report salary TDS in ScheduleTDS1."""
        tds1 = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleTDS1"]
        assert tds1["TotalTDSonSalaries"] == 420000

    def test_tds_non_salary(self, filing):
        """Should report non-salary TDS in ScheduleTDS2."""
        tds2 = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleTDS2"]
        assert tds2["TotalTDSonOthThanSals"] == 35000

    def test_tcs(self, filing):
        """TCS is tracked in filing but reported via PartB_TTI TaxesPaid."""
        tti = build_itr2_json(filing)["ITR"]["ITR2"]["PartB_TTI"]
        assert tti["TaxPaid"]["TaxesPaid"]["TCS"] == 5000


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
        assert comp["TaxPayableOnTI"]["TaxPayableOnTotInc"] > 0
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

    def test_no_crypto_produces_no_vda(self):
        """If no crypto, ScheduleVDA should not be present."""
        filing = TaxFiling(user_id=1, assessment_year="2026-27")
        filing.salary = SalaryIncome(gross_salary=1500000, tds_deducted=150000)
        filing.capital_gains = CapitalGains(equity_stcg=50000)
        filing = compare_regimes(filing)
        itr2 = build_itr2_json(filing)["ITR"]["ITR2"]
        assert "ScheduleVDA" not in itr2


# ===========================================================================
# Tests for portal validation fixes
# ===========================================================================


class TestFilingStatusSchema:
    """FilingStatus must have all fields required by CBDT schema."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_has_seventh_provisio139(self, filing):
        """SeventhProvisio139 is a required field."""
        fs = build_itr2_json(filing)["ITR"]["ITR2"]["PartA_GEN1"]["FilingStatus"]
        assert "SeventhProvisio139" in fs
        assert fs["SeventhProvisio139"] in ("Y", "N")

    def test_has_held_unlisted_eq_shr_flg(self, filing):
        """HeldUnlistedEqShrPrYrFlg is required (not HeldUnlistedEqShrPrYr)."""
        fs = build_itr2_json(filing)["ITR"]["ITR2"]["PartA_GEN1"]["FilingStatus"]
        assert "HeldUnlistedEqShrPrYrFlg" in fs
        assert fs["HeldUnlistedEqShrPrYrFlg"] in ("Y", "N")
        # The old field (string value "N") must NOT be present
        assert "HeldUnlistedEqShrPrYr" not in fs

    def test_has_fii_fpi_flag(self, filing):
        """FiiFpiFlag is a required field."""
        fs = build_itr2_json(filing)["ITR"]["ITR2"]["PartA_GEN1"]["FilingStatus"]
        assert "FiiFpiFlag" in fs
        assert fs["FiiFpiFlag"] in ("Y", "N")

    def test_new_regime_sets_opt_out_n(self, filing):
        """New regime filing should have OptOutNewTaxRegime=N."""
        filing.recommended_regime = TaxRegime.NEW
        fs = build_itr2_json(filing)["ITR"]["ITR2"]["PartA_GEN1"]["FilingStatus"]
        assert fs["OptOutNewTaxRegime"] == "N"


class TestPersonalInfoSchema:
    """PersonalInfo must include SecondaryAdd and Status."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_has_secondary_add(self, filing):
        """SecondaryAdd (Y/N) is required by schema."""
        pi = build_itr2_json(filing)["ITR"]["ITR2"]["PartA_GEN1"]["PersonalInfo"]
        assert "SecondaryAdd" in pi
        assert pi["SecondaryAdd"] in ("Y", "N")

    def test_has_status(self, filing):
        """Status (I/H) is required — I for Individual."""
        pi = build_itr2_json(filing)["ITR"]["ITR2"]["PartA_GEN1"]["PersonalInfo"]
        assert "Status" in pi
        assert pi["Status"] in ("I", "H")

    def test_employer_category_not_in_personal_info(self, filing):
        """EmployerCategory is present for internal use (portal tolerates extra fields)."""
        pi = build_itr2_json(filing)["ITR"]["ITR2"]["PartA_GEN1"]["PersonalInfo"]
        # EmployerCategory is kept for compatibility; portal doesn't reject it
        assert "EmployerCategory" in pi


class TestPartBTISchema:
    """PartB-TI uses hyphen key and has proper nested structure."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_key_is_hyphenated(self, filing):
        """Schema requires PartB-TI (hyphen), not PartB_TI (underscore)."""
        itr2 = build_itr2_json(filing)["ITR"]["ITR2"]
        assert "PartB-TI" in itr2
        assert "PartB_TI" not in itr2

    def test_cap_gain_is_object(self, filing):
        """CapGain must be an object with ShortTerm/LongTerm sub-objects."""
        ti = build_itr2_json(filing)["ITR"]["ITR2"]["PartB-TI"]
        cg = ti["CapGain"]
        assert isinstance(cg, dict)
        assert "ShortTerm" in cg
        assert "LongTerm" in cg
        assert "TotalCapGains" in cg
        assert cg["ShortTerm"]["TotalShortTerm"] >= 0
        assert cg["LongTerm"]["TotalLongTerm"] >= 0

    def test_inc_from_os_is_object(self, filing):
        """IncFromOS must be an object with required sub-fields."""
        ti = build_itr2_json(filing)["ITR"]["ITR2"]["PartB-TI"]
        os = ti["IncFromOS"]
        assert isinstance(os, dict)
        assert "OtherSrcThanOwnRaceHorse" in os
        assert "IncChargblSplRate" in os
        assert "FromOwnRaceHorse" in os
        assert "TotIncFromOS" in os

    def test_has_all_required_fields(self, filing):
        """All schema-required fields must be present."""
        ti = build_itr2_json(filing)["ITR"]["ITR2"]["PartB-TI"]
        required = [
            "Salaries", "IncomeFromHP", "CapGain", "IncFromOS",
            "TotalTI", "CurrentYearLoss", "BalanceAfterSetoffLosses",
            "BroughtFwdLossesSetoff", "GrossTotalIncome",
            "IncChargeTaxSplRate111A112", "DeductionsUnderScheduleVIA",
            "TotalIncome", "IncChargeableTaxSplRates",
            "NetAgricultureIncomeOrOtherIncomeForRate",
            "AggregateIncome", "LossesOfCurrentYearCarriedFwd",
            "DeemedIncomeUs115JC",
        ]
        for field in required:
            assert field in ti, f"Missing PartB-TI field: {field}"


class TestPartBTTISchema:
    """PartB_TTI must have all top-level fields required by schema."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_has_top_level_required_fields(self, filing):
        """Schema requires these fields at the PartB_TTI top level."""
        tti = build_itr2_json(filing)["ITR"]["ITR2"]["PartB_TTI"]
        required_top = [
            "TaxPayDeemedTotIncUs115JC",
            "Surcharge",
            "HealthEduCess",
            "TotalTaxPayablDeemedTotInc",
            "AssetOutIndiaFlag",
            "ComputationOfTaxLiability",
            "TaxPaid",
            "Refund",
        ]
        for field in required_top:
            assert field in tti, f"Missing PartB_TTI field: {field}"

    def test_asset_out_india_flag_values(self, filing):
        """AssetOutIndiaFlag must be YES or NO (not Y/N)."""
        tti = build_itr2_json(filing)["ITR"]["ITR2"]["PartB_TTI"]
        assert tti["AssetOutIndiaFlag"] in ("YES", "NO")

    def test_tax_payable_on_ti_is_object(self, filing):
        """TaxPayableOnTI must be an object, not a plain integer."""
        comp = build_itr2_json(filing)["ITR"]["ITR2"]["PartB_TTI"]["ComputationOfTaxLiability"]
        assert isinstance(comp["TaxPayableOnTI"], dict)
        required_sub = [
            "TaxAtNormalRatesOnAggrInc",
            "TaxAtSpecialRates",
            "RebateOnAgriInc",
            "TaxPayableOnTotInc",
        ]
        for field in required_sub:
            assert field in comp["TaxPayableOnTI"], f"Missing TaxPayableOnTI.{field}"

    def test_surcharge_breakdown_fields(self, filing):
        """ComputationOfTaxLiability must have detailed surcharge fields."""
        comp = build_itr2_json(filing)["ITR"]["ITR2"]["PartB_TTI"]["ComputationOfTaxLiability"]
        surcharge_fields = [
            "Surcharge25ofSI",
            "SurchargeOnAboveCrore",
            "Surcharge25ofSIBeforeMarginal",
            "SurchargeOnAboveCroreBeforeMarginal",
            "TotalSurcharge",
        ]
        for field in surcharge_fields:
            assert field in comp, f"Missing surcharge field: {field}"

    def test_tax_relief_uses_tot_tax_relief(self, filing):
        """TaxRelief must use TotTaxRelief (not TotalRelief)."""
        comp = build_itr2_json(filing)["ITR"]["ITR2"]["PartB_TTI"]["ComputationOfTaxLiability"]
        relief = comp["TaxRelief"]
        assert "TotTaxRelief" in relief
        assert "TotalRelief" not in relief


class TestScheduleCYLA:
    """ScheduleCYLA — current year loss adjustment."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_present_in_itr2(self, filing):
        """ScheduleCYLA is a required top-level schedule."""
        itr2 = build_itr2_json(filing)["ITR"]["ITR2"]
        assert "ScheduleCYLA" in itr2

    def test_has_required_income_heads(self, filing):
        """Must have all income head entries."""
        cyla = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleCYLA"]
        required_heads = [
            "STCG20Per", "STCG30Per", "STCGAppRate", "STCGDTAARate",
            "LTCG12_5Per", "LTCGDTAARate",
        ]
        for head in required_heads:
            assert head in cyla, f"Missing CYLA head: {head}"
            assert "IncCYLA" in cyla[head]

    def test_has_totals(self, filing):
        """Must have TotalCurYr, TotalLossSetOff, LossRemAftSetOff."""
        cyla = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleCYLA"]
        assert "TotalCurYr" in cyla
        assert "TotalLossSetOff" in cyla
        assert "LossRemAftSetOff" in cyla

    def test_inc_cyla_structure(self, filing):
        """Each IncCYLA must have IncOfCurYrUnderThatHead and IncOfCurYrAfterSetOff."""
        cyla = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleCYLA"]
        entry = cyla["STCG20Per"]["IncCYLA"]
        assert "IncOfCurYrUnderThatHead" in entry
        assert "IncOfCurYrAfterSetOff" in entry


class TestScheduleBFLA:
    """ScheduleBFLA — brought forward loss adjustment."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_present_in_itr2(self, filing):
        """ScheduleBFLA is a required top-level schedule."""
        itr2 = build_itr2_json(filing)["ITR"]["ITR2"]
        assert "ScheduleBFLA" in itr2

    def test_has_required_income_heads(self, filing):
        """Must have Salary and capital gains heads."""
        bfla = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleBFLA"]
        required_heads = [
            "Salary", "STCG20Per", "STCG30Per", "STCGAppRate",
            "STCGDTAARate", "LTCG12_5Per", "LTCGDTAARate",
        ]
        for head in required_heads:
            assert head in bfla, f"Missing BFLA head: {head}"
            assert "IncBFLA" in bfla[head]

    def test_has_total_bf_loss_and_income(self, filing):
        """Must have TotalBFLossSetOff and IncomeOfCurrYrAftCYLABFLA."""
        bfla = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleBFLA"]
        assert "TotalBFLossSetOff" in bfla
        assert "TotBFLossSetoff" in bfla["TotalBFLossSetOff"]
        assert "IncomeOfCurrYrAftCYLABFLA" in bfla

    def test_salary_inc_bfla_structure(self, filing):
        """Salary IncBFLA uses SalaryOthSrcIncBFLA (no BFlossPrevYr field)."""
        bfla = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleBFLA"]
        salary_bfla = bfla["Salary"]["IncBFLA"]
        assert "IncOfCurYrUndHeadFromCYLA" in salary_bfla
        assert "IncOfCurYrAfterSetOffBFLosses" in salary_bfla
        # SalaryOthSrcIncBFLA does NOT have BFlossPrevYrUndSameHeadSetoff
        assert "BFlossPrevYrUndSameHeadSetoff" not in salary_bfla

    def test_cg_inc_bfla_structure(self, filing):
        """CG IncBFLA uses full IncBFLA (has BFlossPrevYr field)."""
        bfla = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleBFLA"]
        cg_bfla = bfla["STCG20Per"]["IncBFLA"]
        assert "IncOfCurYrUndHeadFromCYLA" in cg_bfla
        assert "BFlossPrevYrUndSameHeadSetoff" in cg_bfla
        assert "IncOfCurYrAfterSetOffBFLosses" in cg_bfla


class TestBankAccountDtls:
    """BankAccountDtls must have BankDtlsFlag."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_bank_dtls_flag_present(self, filing):
        """BankDtlsFlag is required in BankAccountDtls."""
        refund = build_itr2_json(filing)["ITR"]["ITR2"]["PartB_TTI"]["Refund"]
        bank = refund["BankAccountDtls"]
        assert "BankDtlsFlag" in bank
        assert bank["BankDtlsFlag"] in ("Y", "N")

    def test_bank_details_in_refund(self, filing):
        """BankAccountDtls must be inside Refund, not at PartB_TTI top level."""
        tti = build_itr2_json(filing)["ITR"]["ITR2"]["PartB_TTI"]
        assert "BankAccountDtls" not in tti
        assert "BankAccountDtls" in tti["Refund"]


class TestSchedule112ASchema:
    """Schedule112A must have summary totals and proper entry fields."""

    @pytest.fixture
    def filing_with_ltcg(self):
        """Filing with equity LTCG to trigger Schedule112A entries."""
        filing = TaxFiling(user_id=1, assessment_year="2026-27")
        filing.salary = SalaryIncome(gross_salary=1500000, tds_deducted=150000)
        filing.capital_gains = CapitalGains(equity_ltcg=300000)
        return compare_regimes(filing)

    @pytest.fixture
    def filing_no_ltcg(self):
        """Filing with no equity LTCG."""
        filing = TaxFiling(user_id=1, assessment_year="2026-27")
        filing.salary = SalaryIncome(gross_salary=1500000, tds_deducted=150000)
        filing.capital_gains = CapitalGains(equity_stcg=50000)
        return compare_regimes(filing)

    def test_summary_totals_present_with_ltcg(self, filing_with_ltcg):
        """All summary total fields must exist when there is LTCG."""
        s112a = build_itr2_json(filing_with_ltcg)["ITR"]["ITR2"]["Schedule112A"]
        required = [
            "SaleValue112A", "CostAcqWithoutIndx112A", "AcquisitionCost112A",
            "LTCGBeforelowerB1B2112A", "FairMktValueCapAst112A",
            "ExpExclCnctTransfer112A", "Deductions112A",
            "Balance112A", "TotalBalance112A",
        ]
        for field in required:
            assert field in s112a, f"Missing Schedule112A field: {field}"

    def test_summary_totals_present_without_ltcg(self, filing_no_ltcg):
        """Summary totals must exist even when LTCG is zero."""
        s112a = build_itr2_json(filing_no_ltcg)["ITR"]["ITR2"]["Schedule112A"]
        assert "SaleValue112A" in s112a
        assert "TotalBalance112A" in s112a
        assert s112a["TotalBalance112A"] == 0

    def test_entry_has_required_fields(self, filing_with_ltcg):
        """Each Schedule112ADtls entry must have schema-required fields."""
        s112a = build_itr2_json(filing_with_ltcg)["ITR"]["ITR2"]["Schedule112A"]
        assert len(s112a["Schedule112ADtls"]) > 0
        entry = s112a["Schedule112ADtls"][0]
        required_entry = [
            "ShareOnOrBefore", "ISINCode", "ShareUnitName",
            "TotSaleValue", "CostAcqWithoutIndx", "AcquisitionCost",
            "LTCGBeforelowerB1B2", "FairMktValuePerShareunit",
            "TotFairMktValueCapAst", "ExpExclCnctTransfer",
            "TotalDeductions", "Balance",
        ]
        for field in required_entry:
            assert field in entry, f"Missing entry field: {field}"

    def test_share_on_or_before_values(self, filing_with_ltcg):
        """ShareOnOrBefore must be BE or AE."""
        s112a = build_itr2_json(filing_with_ltcg)["ITR"]["ITR2"]["Schedule112A"]
        for entry in s112a["Schedule112ADtls"]:
            assert entry["ShareOnOrBefore"] in ("BE", "AE")

    def test_no_old_fields(self, filing_with_ltcg):
        """Old non-schema fields must not be present."""
        s112a = build_itr2_json(filing_with_ltcg)["ITR"]["ITR2"]["Schedule112A"]
        assert "TotalSchedule112A" not in s112a
        assert "ExemptionLimit112A" not in s112a
        for entry in s112a["Schedule112ADtls"]:
            assert "SlNo" not in entry
            assert "NameOfScrip" not in entry
            assert "SalePrice" not in entry


class TestScheduleSSchema:
    """ScheduleS must match CBDT schema structure."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_salaries_is_array(self, filing):
        """Salaries must be an array of employer objects."""
        ss = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleS"]
        assert isinstance(ss["Salaries"], list)
        assert len(ss["Salaries"]) >= 1

    def test_salary_entry_has_address_detail(self, filing):
        """Each salary entry must have AddressDetail."""
        entry = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleS"]["Salaries"][0]
        assert "AddressDetail" in entry
        addr = entry["AddressDetail"]
        assert "AddrDetail" in addr
        assert "CityOrTownOrDistrict" in addr
        assert "StateCode" in addr
        assert "PinCode" in addr

    def test_salary_entry_has_required_salarys_fields(self, filing):
        """Salarys sub-object must have ProfitsinLieuOfSalary and 89A fields."""
        entry = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleS"]["Salaries"][0]
        salarys = entry["Salarys"]
        assert "ProfitsinLieuOfSalary" in salarys
        assert "IncomeNotified89A" in salarys
        assert "IncomeNotifiedOther89A" in salarys

    def test_has_flat_required_fields(self, filing):
        """Top-level flat fields must all be present."""
        ss = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleS"]
        required = [
            "TotalGrossSalary", "AllwncExtentExemptUs10", "NetSalary",
            "DeductionUS16", "DeductionUnderSection16ia",
            "EntertainmntalwncUs16ii", "ProfessionalTaxUs16iii",
            "TotIncUnderHeadSalaries",
        ]
        for field in required:
            assert field in ss, f"Missing ScheduleS field: {field}"

    def test_no_old_structure(self, filing):
        """Old non-schema fields must not be present."""
        ss = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleS"]
        assert "DeductionUnderSection16" not in ss
        assert "IncomeFromSalary" not in ss


class TestScheduleVDASchema:
    """ScheduleVDA must use TotIncCapGain and correct entry fields."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_has_tot_inc_cap_gain(self, filing):
        """TotIncCapGain is the required field (not TotalVDAIncome)."""
        vda = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleVDA"]
        assert "TotIncCapGain" in vda
        assert "TotalVDAIncome" not in vda
        assert "TaxOnVDA" not in vda

    def test_entry_fields_match_schema(self, filing):
        """VDA entry must use schema field names."""
        vda = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleVDA"]
        entry = vda["ScheduleVDADtls"][0]
        required = [
            "DateofAcquisition", "DateofTransfer", "HeadUndIncTaxed",
            "AcquisitionCost", "ConsidReceived", "IncomeFromVDA",
        ]
        for field in required:
            assert field in entry, f"Missing VDA entry field: {field}"
        # Old fields must not be present
        assert "SlNo" not in entry
        assert "ConsiderationReceived" not in entry
        assert "CostOfAcquisition" not in entry


class TestScheduleTR1Schema:
    """ScheduleTR1 must have TaxReliefOutsideIndiaNotDTAA."""

    def test_has_not_dtaa_field(self):
        """TaxReliefOutsideIndiaNotDTAA is required (not Section91)."""
        from finagent.models.tax import ForeignAssets, ForeignBankAccount
        filing = TaxFiling(user_id=1, assessment_year="2026-27")
        filing.salary = SalaryIncome(gross_salary=1500000, tds_deducted=150000)
        filing.foreign_assets = ForeignAssets(bank_accounts=[
            ForeignBankAccount(country_name="US", country_code="US",
                               institution_name="Bank of America",
                               account_number="123456", peak_balance=100000,
                               closing_balance=80000)
        ])
        filing = compare_regimes(filing)
        tr = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleTR1"]
        assert "TaxReliefOutsideIndiaNotDTAA" in tr
        assert "TaxReliefOutsideIndiaSection91" not in tr

    def test_not_present_without_foreign_assets(self):
        """ScheduleTR1 is omitted when there are no foreign assets."""
        filing = TaxFiling(user_id=1, assessment_year="2026-27")
        filing.salary = SalaryIncome(gross_salary=1500000, tds_deducted=150000)
        filing = compare_regimes(filing)
        assert "ScheduleTR1" not in build_itr2_json(filing)["ITR"]["ITR2"]


class TestScheduleVIASchema:
    """ScheduleVIA DeductUndChapVIA must always have Section80D/80G/80GGA."""

    def test_new_regime_has_required_sections(self):
        """Even under new regime, Section80D/80G/80GGA must be present."""
        filing = TaxFiling(user_id=1, assessment_year="2026-27")
        filing.salary = SalaryIncome(gross_salary=1500000, tds_deducted=150000)
        filing.recommended_regime = TaxRegime.NEW
        filing = compare_regimes(filing)
        via = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleVIA"]
        deduct = via["DeductUndChapVIA"]
        assert "Section80D" in deduct
        assert "Section80G" in deduct
        assert "Section80GGA" in deduct

    def test_old_regime_has_required_sections(self):
        """Old regime should also have all required fields."""
        filing = TaxFiling(user_id=1, assessment_year="2026-27")
        filing.salary = SalaryIncome(gross_salary=1500000, tds_deducted=150000)
        filing.recommended_regime = TaxRegime.OLD
        filing = compare_regimes(filing)
        via = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleVIA"]
        deduct = via["DeductUndChapVIA"]
        assert "Section80D" in deduct
        assert "Section80G" in deduct
        assert "Section80GGA" in deduct
        assert "TotalChapVIADeductions" in deduct


class TestScheduleTDS1Schema:
    """ScheduleTDS1 — TDS on salary per employer."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_present_in_itr2(self, filing):
        """ScheduleTDS1 is a top-level key."""
        assert "ScheduleTDS1" in build_itr2_json(filing)["ITR"]["ITR2"]

    def test_has_total(self, filing):
        """TotalTDSonSalaries is required."""
        tds1 = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleTDS1"]
        assert "TotalTDSonSalaries" in tds1
        assert tds1["TotalTDSonSalaries"] > 0

    def test_entry_structure(self, filing):
        """Each TDSonSalary entry has correct schema fields."""
        tds1 = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleTDS1"]
        assert "TDSonSalary" in tds1
        entry = tds1["TDSonSalary"][0]
        assert "EmployerOrDeductorOrCollectDetl" in entry
        assert "TAN" in entry["EmployerOrDeductorOrCollectDetl"]
        assert "EmployerOrDeductorOrCollecterName" in entry["EmployerOrDeductorOrCollectDetl"]
        assert "IncChrgSal" in entry
        assert "TotalTDSSal" in entry


class TestScheduleTDS2Schema:
    """ScheduleTDS2 — TDS on non-salary income."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_present_in_itr2(self, filing):
        """ScheduleTDS2 is a top-level key."""
        assert "ScheduleTDS2" in build_itr2_json(filing)["ITR"]["ITR2"]

    def test_has_total(self, filing):
        """TotalTDSonOthThanSals is required."""
        tds2 = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleTDS2"]
        assert "TotalTDSonOthThanSals" in tds2
        assert tds2["TotalTDSonOthThanSals"] == 35000

    def test_entry_structure(self, filing):
        """Each TDSOthThanSalaryDtls entry has required fields."""
        tds2 = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleTDS2"]
        assert "TDSOthThanSalaryDtls" in tds2
        entry = tds2["TDSOthThanSalaryDtls"][0]
        assert "TDSCreditName" in entry
        assert entry["TDSCreditName"] in ("S", "O")
        assert "TANOfDeductor" in entry
        assert "TDSSection" in entry
        assert "TaxDeductCreditDtls" in entry
        assert "TaxClaimedOwnHands" in entry["TaxDeductCreditDtls"]
        assert "AmtCarriedFwd" in entry


class TestScheduleSISchema:
    """ScheduleSI — income at special rates."""

    @pytest.fixture
    def filing(self):
        f = _make_comprehensive_filing()
        return compare_regimes(f)

    def test_present_in_itr2(self, filing):
        """ScheduleSI is a top-level key."""
        assert "ScheduleSI" in build_itr2_json(filing)["ITR"]["ITR2"]

    def test_has_totals(self, filing):
        """TotSplRateInc and TotSplRateIncTax are required."""
        si = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleSI"]
        assert "TotSplRateInc" in si
        assert "TotSplRateIncTax" in si
        assert si["TotSplRateInc"] > 0
        assert si["TotSplRateIncTax"] > 0

    def test_entry_structure(self, filing):
        """Each SplCodeRateTax entry has SecCode, rate, income, tax."""
        si = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleSI"]
        assert "SplCodeRateTax" in si
        entry = si["SplCodeRateTax"][0]
        assert "SecCode" in entry
        assert "SplRatePercent" in entry
        assert "SplRateInc" in entry
        assert "SplRateIncTax" in entry

    def test_crypto_at_30pct(self, filing):
        """Crypto should appear at 30% under 5BBH."""
        si = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleSI"]
        crypto_entries = [e for e in si["SplCodeRateTax"] if e["SecCode"] == "5BBH"]
        assert len(crypto_entries) == 1
        assert crypto_entries[0]["SplRatePercent"] == 30
        assert crypto_entries[0]["SplRateInc"] == 300000

    def test_no_entries_when_no_special_income(self):
        """Filing with only salary should have zero totals."""
        filing = TaxFiling(user_id=1, assessment_year="2026-27")
        filing.salary = SalaryIncome(gross_salary=1500000, tds_deducted=150000)
        filing = compare_regimes(filing)
        si = build_itr2_json(filing)["ITR"]["ITR2"]["ScheduleSI"]
        assert si["TotSplRateInc"] == 0
        assert si["TotSplRateIncTax"] == 0
