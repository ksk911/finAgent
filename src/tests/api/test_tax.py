"""Unit tests for tax API endpoints.

Covers:
- POST /tax/upload — parses document and persists extraction
- GET /tax/summary/{ay} — returns correct filing summary structure
- POST /tax/manual-input/{ay} — accepts manually entered data and persists
- GET /tax/documents/{ay} — lists uploaded documents

Requirements: 10.1, 10.2, 10.3
"""
from __future__ import annotations

import dataclasses
from io import BytesIO
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from finagent.main import app
from finagent.models.tax import (
    TaxFiling,
    ITRForm,
    SalaryIncome,
    OtherIncome,
    InterestIncome,
    CapitalGains,
    Deductions,
)
from finagent.storage.tax_ops import save_tax_filing, save_tax_document

from tests.conftest import TEST_USER_ID


@pytest.fixture
def client():
    return TestClient(app)


def _sample_filing() -> TaxFiling:
    """Create a representative TaxFiling for testing."""
    return TaxFiling(
        user_id=TEST_USER_ID,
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
            equity_transactions=[],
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


# ---------------------------------------------------------------------------
# POST /tax/upload
# ---------------------------------------------------------------------------


class TestUploadEndpoint:
    """Tests for POST /tax/upload (Requirements 10.1, 10.2)."""

    def test_upload_parses_and_persists(self, client):
        """Upload endpoint parses a document and returns extraction info."""

        @dataclasses.dataclass
        class FakeParsed:
            confidence: float = 0.92

        fake_parsed = [FakeParsed()]

        with patch("finagent.api.tax._tax_registry") as mock_registry:
            mock_registry.parse.return_value = ("tax", fake_parsed)

            pdf_content = b"%PDF-1.4 fake content"
            resp = client.post(
                "/tax/upload",
                files=[("files", ("Form16.pdf", BytesIO(pdf_content), "application/pdf"))],
                data={"password": "", "assessment_year": "2026-27"},
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert len(data["results"]) == 1

        result = data["results"][0]
        assert result["filename"] == "Form16.pdf"
        assert "doc_type" in result
        assert "confidence" in result
        assert "doc_id" in result
        assert result["doc_id"] > 0
        assert result["domain"] == "tax"

    def test_upload_error_when_no_connector_matches(self, client):
        """Upload returns error entry when no connector can handle the file."""
        with patch("finagent.api.tax._tax_registry") as mock_registry:
            mock_registry.parse.side_effect = ValueError("No connector can handle: mystery.pdf")

            pdf_content = b"%PDF-1.4 unknown doc"
            resp = client.post(
                "/tax/upload",
                files=[("files", ("mystery.pdf", BytesIO(pdf_content), "application/pdf"))],
                data={"password": "", "assessment_year": "2026-27"},
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert len(data["results"]) == 1

        result = data["results"][0]
        assert result["filename"] == "mystery.pdf"
        assert "error" in result
        assert "No connector" in result["error"]

    def test_upload_multiple_files(self, client):
        """Upload endpoint handles multiple files in a single request."""

        @dataclasses.dataclass
        class FakeParsed:
            confidence: float = 0.85

        with patch("finagent.api.tax._tax_registry") as mock_registry:
            mock_registry.parse.return_value = ("tax", [FakeParsed()])

            files = [
                ("files", ("Form16.pdf", BytesIO(b"%PDF-1.4 f1"), "application/pdf")),
                ("files", ("Bank_Interest.pdf", BytesIO(b"%PDF-1.4 f2"), "application/pdf")),
            ]
            resp = client.post(
                "/tax/upload",
                files=files,
                data={"password": "", "assessment_year": "2026-27"},
            )

        assert resp.status_code == 200
        data = resp.json()
        assert len(data["results"]) == 2
        filenames = [r["filename"] for r in data["results"]]
        assert "Form16.pdf" in filenames
        assert "Bank_Interest.pdf" in filenames


# ---------------------------------------------------------------------------
# GET /tax/summary/{ay}
# ---------------------------------------------------------------------------


class TestSummaryEndpoint:
    """Tests for GET /tax/summary/{ay} (Requirements 10.1, 10.3)."""

    def test_summary_returns_correct_structure(self, client):
        """Summary endpoint returns full filing structure."""
        filing = _sample_filing()
        save_tax_filing(filing)

        resp = client.get("/tax/summary/2026-27")

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"

        summary = data["summary"]
        assert summary["assessment_year"] == "2026-27"
        assert summary["financial_year"] == "2025-26"
        assert summary["itr_form"] == "ITR-2"
        assert summary["status"] == "draft"

        # Income section
        assert "income" in summary
        assert "salary" in summary["income"]
        assert "capital_gains" in summary["income"]
        assert "other_income" in summary["income"]

        # Deductions section
        assert "deductions" in summary
        assert summary["deductions"]["epf_contribution"] == 96000

        # Computation section
        assert "computation" in summary
        assert "old_regime" in summary["computation"]
        assert "new_regime" in summary["computation"]
        assert "recommended_regime" in summary["computation"]
        assert "savings_from_recommendation" in summary["computation"]

    def test_summary_404_when_no_filing(self, client):
        """Summary endpoint returns 404 when no filing exists."""
        resp = client.get("/tax/summary/2099-00")

        assert resp.status_code == 404
        assert "No tax filing found" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# POST /tax/manual-input/{ay}
# ---------------------------------------------------------------------------


class TestManualInputEndpoint:
    """Tests for POST /tax/manual-input/{ay} (Requirements 10.1, 10.3)."""

    def test_manual_input_persists_data(self, client):
        """Manual input endpoint persists interest and CG amounts."""
        payload = {
            "savings_interest": 15000,
            "fd_interest": 45000,
            "equity_stcg": 12000,
            "equity_ltcg": 55000,
        }

        resp = client.post("/tax/manual-input/2026-27", json=payload)

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["assessment_year"] == "2026-27"
        assert set(payload.keys()).issubset(set(data["fields_updated"]))

    def test_manual_input_values_retrievable_via_summary(self, client):
        """Manually entered data is retrievable through the summary endpoint."""
        payload = {
            "savings_interest": 15000,
            "fd_interest": 45000,
            "equity_stcg": 12000,
        }

        client.post("/tax/manual-input/2026-27", json=payload)

        resp = client.get("/tax/summary/2026-27")
        assert resp.status_code == 200

        summary = resp.json()["summary"]
        assert summary["income"]["interest_income"]["savings_interest"] == 15000
        assert summary["income"]["interest_income"]["fd_interest"] == 45000
        assert summary["income"]["capital_gains"]["equity_stcg"] == 12000

    def test_manual_input_creates_filing_if_none_exists(self, client):
        """Manual input creates a new filing if one doesn't exist for the AY."""
        # No prior filing for this AY
        resp = client.post("/tax/manual-input/2025-26", json={"fd_interest": 20000})

        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"

        # Verify filing now exists
        summary_resp = client.get("/tax/summary/2025-26")
        assert summary_resp.status_code == 200
        assert summary_resp.json()["summary"]["income"]["interest_income"]["fd_interest"] == 20000

    def test_manual_input_updates_existing_filing(self, client):
        """Manual input updates an existing filing without overwriting other data."""
        # Create a filing with salary data
        filing = _sample_filing()
        save_tax_filing(filing)

        # Add manual interest data
        resp = client.post("/tax/manual-input/2026-27", json={"fd_interest": 99000})
        assert resp.status_code == 200

        # Verify salary is preserved and interest updated
        summary_resp = client.get("/tax/summary/2026-27")
        summary = summary_resp.json()["summary"]
        assert summary["income"]["salary"]["gross_salary"] == 1800000
        assert summary["income"]["interest_income"]["fd_interest"] == 99000

    def test_manual_input_foreign_assets_single_account(self, client):
        """Foreign assets with one custodial account persists and is retrievable."""
        filing = _sample_filing()
        save_tax_filing(filing)

        resp = client.post("/tax/manual-input/2026-27", json={
            "foreign_assets": {
                "custodial_accounts": [{
                    "institution_name": "Interactive Brokers",
                    "country_name": "United States",
                    "country_code": "US",
                    "account_number": "U1234567",
                    "peak_balance": 1000000,
                    "closing_balance": 800000,
                }]
            }
        })
        assert resp.status_code == 200

        summary = client.get("/tax/summary/2026-27").json()["summary"]
        fa = summary["income"]["foreign_assets"]
        assert len(fa["custodial_accounts"]) == 1
        assert fa["custodial_accounts"][0]["institution_name"] == "Interactive Brokers"
        assert fa["custodial_accounts"][0]["peak_balance"] == 1000000

    def test_manual_input_foreign_assets_multiple_accounts(self, client):
        """Multiple foreign brokerage accounts persist correctly."""
        filing = _sample_filing()
        save_tax_filing(filing)

        resp = client.post("/tax/manual-input/2026-27", json={
            "foreign_assets": {
                "custodial_accounts": [
                    {
                        "institution_name": "Vested",
                        "country_name": "United States",
                        "country_code": "US",
                        "peak_balance": 500000,
                        "closing_balance": 450000,
                    },
                    {
                        "institution_name": "Interactive Brokers",
                        "country_name": "United States",
                        "country_code": "US",
                        "peak_balance": 2000000,
                        "closing_balance": 1800000,
                    },
                ]
            }
        })
        assert resp.status_code == 200

        summary = client.get("/tax/summary/2026-27").json()["summary"]
        fa = summary["income"]["foreign_assets"]
        assert len(fa["custodial_accounts"]) == 2
        assert fa["custodial_accounts"][0]["institution_name"] == "Vested"
        assert fa["custodial_accounts"][1]["institution_name"] == "Interactive Brokers"

    def test_manual_input_foreign_assets_does_not_overwrite_salary(self, client):
        """Saving foreign assets should not reset other income data."""
        filing = _sample_filing()
        save_tax_filing(filing)

        client.post("/tax/manual-input/2026-27", json={
            "foreign_assets": {
                "custodial_accounts": [{
                    "institution_name": "Vested",
                    "country_code": "US",
                    "peak_balance": 500000,
                }]
            }
        })

        summary = client.get("/tax/summary/2026-27").json()["summary"]
        # Salary should be untouched
        assert summary["income"]["salary"]["gross_salary"] == 1800000
        # FA should be present
        assert len(summary["income"]["foreign_assets"]["custodial_accounts"]) == 1


# ---------------------------------------------------------------------------
# GET /tax/documents/{ay}
# ---------------------------------------------------------------------------


class TestDocumentsEndpoint:
    """Tests for GET /tax/documents/{ay} (Requirements 10.2)."""

    def test_documents_lists_uploaded_docs(self, client):
        """Documents endpoint lists all uploaded documents for an AY."""
        save_tax_document(
            user_id=TEST_USER_ID,
            ay="2026-27",
            filename="Form16_TechCorp.pdf",
            doc_type="form16",
            extraction_result={"gross_salary": 1800000},
            confidence=0.92,
        )
        save_tax_document(
            user_id=TEST_USER_ID,
            ay="2026-27",
            filename="HDFC_Interest.pdf",
            doc_type="bank_interest",
            extraction_result={"fd_interest": 38000},
            confidence=0.85,
        )

        resp = client.get("/tax/documents/2026-27")

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert len(data["documents"]) == 2

        filenames = [d["filename"] for d in data["documents"]]
        assert "Form16_TechCorp.pdf" in filenames
        assert "HDFC_Interest.pdf" in filenames

    def test_documents_empty_when_none_uploaded(self, client):
        """Documents endpoint returns empty list when no documents exist."""
        resp = client.get("/tax/documents/2099-00")

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["documents"] == []

    def test_documents_scoped_by_assessment_year(self, client):
        """Documents endpoint only returns docs for the requested AY."""
        save_tax_document(TEST_USER_ID, "2025-26", "Old.pdf", "form16", {}, 0.9)
        save_tax_document(TEST_USER_ID, "2026-27", "New.pdf", "form16", {}, 0.9)

        resp = client.get("/tax/documents/2026-27")
        docs = resp.json()["documents"]
        assert len(docs) == 1
        assert docs[0]["filename"] == "New.pdf"
