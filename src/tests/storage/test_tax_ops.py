"""Unit tests for tax filing storage operations."""
import pytest

from finagent.models.tax import (
    TaxFiling,
    TaxRegime,
    ITRForm,
    SalaryIncome,
    CapitalGains,
    OtherIncome,
    InterestIncome,
    Deductions,
    TaxComputation,
)
from finagent.storage import get_or_create_user
from finagent.storage.tax_ops import (
    save_tax_filing,
    get_tax_filing,
    save_tax_document,
    list_tax_documents,
    update_filing_status,
)


@pytest.fixture
def user_id():
    return get_or_create_user("test-google-id", "test@test.com", "Test User")


def _sample_filing(user_id: int) -> TaxFiling:
    """Create a representative TaxFiling for testing."""
    return TaxFiling(
        user_id=user_id,
        assessment_year="2026-27",
        financial_year="2025-26",
        itr_form=ITRForm.ITR2,
        status="draft",
        salary=SalaryIncome(
            employer_name="Tech Corp",
            employer_tan="DELT12345E",
            assessment_year="2026-27",
            gross_salary=1800000,
            perquisites=0,
            profits_in_lieu=0,
            hra_exemption=216000,
            lta_exemption=0,
            other_exemptions=0,
            standard_deduction=75000,
            professional_tax=2400,
            entertainment_allowance=0,
            tds_deducted=180000,
            tds_deposited=180000,
        ),
        capital_gains=CapitalGains(
            equity_stcg=8200,
            equity_ltcg=42000,
            equity_ltcg_exempt=42000,
            debt_stcg=0,
            debt_ltcg=0,
            property_stcg=0,
            property_ltcg=0,
            grandfathered_amount=0,
            equity_transactions=[
                {
                    "isin": "INF209K01YN8",
                    "scheme_name": "Motilal Nifty 50",
                    "units": 100,
                    "purchase_date": "2024-01-15",
                    "sale_date": "2025-06-10",
                    "cost": 150000,
                    "sale_value": 192000,
                    "gain": 42000,
                }
            ],
        ),
        other_income=OtherIncome(
            other_sources=0,
        ),
        interest_income=InterestIncome(
            savings_interest=12400,
            fd_interest=38000,
        ),
        deductions=Deductions(
            epf_contribution=96000,
            ppf_contribution=54000,
            elss_investment=0,
            life_insurance=0,
            nsc=0,
            tuition_fees=0,
            home_loan_principal=0,
            sukanya_samriddhi=0,
            tax_saver_fd=0,
            nps_additional=50000,
            self_premium=25000,
            parents_premium=0,
            preventive_health=0,
            education_loan_interest=0,
            donations_100_pct=0,
            donations_50_pct=0,
            savings_interest_deduction=10000,
            home_loan_interest=0,
        ),
    )


class TestSaveTaxFiling:
    def test_create_new_filing(self, user_id):
        filing = _sample_filing(user_id)
        record_id = save_tax_filing(filing)
        assert record_id > 0

    def test_upsert_same_user_ay(self, user_id):
        filing = _sample_filing(user_id)
        id1 = save_tax_filing(filing)

        # Update and save again — should upsert, not duplicate
        filing.status = "computed"
        id2 = save_tax_filing(filing)
        assert id1 == id2

    def test_different_ay_creates_separate_records(self, user_id):
        f1 = _sample_filing(user_id)
        f1.assessment_year = "2025-26"
        id1 = save_tax_filing(f1)

        f2 = _sample_filing(user_id)
        f2.assessment_year = "2026-27"
        id2 = save_tax_filing(f2)

        assert id1 != id2


class TestGetTaxFiling:
    def test_load_round_trip(self, user_id):
        filing = _sample_filing(user_id)
        save_tax_filing(filing)

        loaded = get_tax_filing(user_id, "2026-27")
        assert loaded is not None
        assert loaded.user_id == user_id
        assert loaded.assessment_year == "2026-27"
        assert loaded.itr_form == ITRForm.ITR2
        assert loaded.status == "draft"

    def test_salary_preserved(self, user_id):
        filing = _sample_filing(user_id)
        save_tax_filing(filing)

        loaded = get_tax_filing(user_id, "2026-27")
        assert loaded.salary.employer_name == "Tech Corp"
        assert loaded.salary.gross_salary == 1800000
        assert loaded.salary.tds_deducted == 180000
        assert loaded.salary.hra_exemption == 216000

    def test_capital_gains_preserved(self, user_id):
        filing = _sample_filing(user_id)
        save_tax_filing(filing)

        loaded = get_tax_filing(user_id, "2026-27")
        assert loaded.capital_gains.equity_stcg == 8200
        assert loaded.capital_gains.equity_ltcg == 42000
        assert len(loaded.capital_gains.equity_transactions) == 1
        assert loaded.capital_gains.equity_transactions[0]["isin"] == "INF209K01YN8"

    def test_deep_round_trip_nested_models(self, user_id):
        """Deep round-trip of the trickiest nested models — the migration safety net.

        Covers section_confirmations (dict[str, SectionConfirmation] with
        FieldJudgement list), personal_info.confirmed_sections, and house
        property entries. Characterizes current behavior; must stay identical
        after the dataclass→Pydantic migration.
        """
        from finagent.models.tax import (
            SectionConfirmation, FieldJudgement, HousePropertyEntry,
        )
        filing = _sample_filing(user_id)
        filing.personal_info.name = "Asha"
        filing.personal_info.pan = "ABCDE1234F"
        filing.personal_info.confirmed_sections = ["identity", "bank"]
        filing.section_confirmations["salary"] = SectionConfirmation(
            section="salary",
            confirmed_at="2026-06-24T00:00:00Z",
            judgements=[FieldJudgement(
                field="gross_salary", verdict="matches_source", source="form_16",
            )],
            summary="verified vs Form 16",
        )
        filing.house_property.properties = [
            HousePropertyEntry(property_type="let_out", annual_rent=300000, loan_interest=150000),
        ]
        save_tax_filing(filing)

        loaded = get_tax_filing(user_id, "2026-27")
        assert loaded.personal_info.pan == "ABCDE1234F"
        assert loaded.personal_info.confirmed_sections == ["identity", "bank"]
        sc = loaded.section_confirmations["salary"]
        assert sc.summary == "verified vs Form 16"
        assert sc.judgements[0].field == "gross_salary"
        assert sc.judgements[0].verdict == "matches_source"
        assert loaded.house_property.properties[0].annual_rent == 300000
        assert loaded.house_property.properties[0].property_type == "let_out"

    def test_deductions_preserved(self, user_id):
        filing = _sample_filing(user_id)
        save_tax_filing(filing)

        loaded = get_tax_filing(user_id, "2026-27")
        assert loaded.deductions.epf_contribution == 96000
        assert loaded.deductions.ppf_contribution == 54000
        assert loaded.deductions.nps_additional == 50000
        assert loaded.deductions.sec_80c_total == 150000  # capped

    def test_regime_computations_preserved(self, user_id):
        filing = _sample_filing(user_id)
        filing.old_regime = TaxComputation(
            regime=TaxRegime.OLD,
            gross_total_income=1620600,
            total_deductions=255000,
            taxable_income=1365600,
            tax_on_income=218400,
            surcharge=0,
            cess=8736,
            total_tax_liability=227136,
            tds_already_paid=183800,
            advance_tax_paid=0,
            self_assessment_tax=0,
            tax_refund_or_payable=43336,
            effective_tax_rate=14.0,
            rebate_87a=0,
        )
        filing.new_regime = TaxComputation(
            regime=TaxRegime.NEW,
            gross_total_income=1620600,
            total_deductions=0,
            taxable_income=1545600,
            tax_on_income=241200,
            surcharge=0,
            cess=9648,
            total_tax_liability=250848,
            tds_already_paid=183800,
            advance_tax_paid=0,
            self_assessment_tax=0,
            tax_refund_or_payable=67048,
            effective_tax_rate=15.5,
            rebate_87a=0,
        )
        filing.recommended_regime = TaxRegime.OLD
        filing.savings_from_recommendation = 23712
        save_tax_filing(filing)

        loaded = get_tax_filing(user_id, "2026-27")
        assert loaded.old_regime is not None
        assert loaded.old_regime.regime == TaxRegime.OLD
        assert loaded.old_regime.total_tax_liability == 227136
        assert loaded.new_regime is not None
        assert loaded.new_regime.regime == TaxRegime.NEW
        assert loaded.new_regime.total_tax_liability == 250848
        assert loaded.recommended_regime == TaxRegime.OLD
        assert loaded.savings_from_recommendation == 23712

    def test_not_found_returns_none(self, user_id):
        result = get_tax_filing(user_id, "2099-00")
        assert result is None

    def test_isolation_between_users(self, user_id):
        filing = _sample_filing(user_id)
        save_tax_filing(filing)

        user2 = get_or_create_user("other-google", "other@test.com", "Other")
        assert get_tax_filing(user2, "2026-27") is None


class TestSaveTaxDocument:
    def test_save_and_list(self, user_id):
        doc_id = save_tax_document(
            user_id=user_id,
            ay="2026-27",
            filename="Form16_TechCorp.pdf",
            doc_type="form16",
            extraction_result={"gross_salary": 1800000, "tds": 180000},
            confidence=0.92,
        )
        assert doc_id > 0

        docs = list_tax_documents(user_id, "2026-27")
        assert len(docs) == 1
        assert docs[0]["filename"] == "Form16_TechCorp.pdf"
        assert docs[0]["doc_type"] == "form16"
        assert docs[0]["confidence"] == 0.92
        assert docs[0]["extraction_json"]["gross_salary"] == 1800000

    def test_multiple_documents(self, user_id):
        save_tax_document(user_id, "2026-27", "Form16.pdf", "form16", {"salary": 1800000}, 0.9)
        save_tax_document(user_id, "2026-27", "HDFC_Interest.pdf", "bank_interest", {"fd_interest": 38000}, 0.85)
        save_tax_document(user_id, "2026-27", "CAMS_CG.pdf", "mf_cg", {"ltcg": 42000}, 0.88)

        docs = list_tax_documents(user_id, "2026-27")
        assert len(docs) == 3
        doc_types = {d["doc_type"] for d in docs}
        assert doc_types == {"form16", "bank_interest", "mf_cg"}

    def test_documents_scoped_by_ay(self, user_id):
        save_tax_document(user_id, "2025-26", "Old_Form16.pdf", "form16", {}, 0.9)
        save_tax_document(user_id, "2026-27", "New_Form16.pdf", "form16", {}, 0.9)

        assert len(list_tax_documents(user_id, "2025-26")) == 1
        assert len(list_tax_documents(user_id, "2026-27")) == 1

    def test_documents_scoped_by_user(self, user_id):
        save_tax_document(user_id, "2026-27", "MyForm16.pdf", "form16", {}, 0.9)

        user2 = get_or_create_user("other-google", "other@test.com", "Other")
        assert list_tax_documents(user2, "2026-27") == []


class TestUpdateFilingStatus:
    def test_status_update(self, user_id):
        filing = _sample_filing(user_id)
        save_tax_filing(filing)

        update_filing_status(user_id, "2026-27", "computed")
        loaded = get_tax_filing(user_id, "2026-27")
        assert loaded.status == "computed"

    def test_status_transitions(self, user_id):
        filing = _sample_filing(user_id)
        save_tax_filing(filing)

        for status in ["documents_parsed", "computed", "validated", "exported"]:
            update_filing_status(user_id, "2026-27", status)
            loaded = get_tax_filing(user_id, "2026-27")
            assert loaded.status == status
