"""Tests for BankInterestConnector — detection, bank-name classification, manual fallback.

No pdfplumber mocking: the *decision* logic is pure (tested with text strings),
and the I/O path uses the real pdfplumber (an unreadable dummy PDF → "" → the
expected negative result).
"""
import pytest
from pathlib import Path

from finagent.connectors.bank_interest import (
    BankInterestConnector,
    BankInterestResult,
    _is_bank_cert,
    _bank_name_from_text,
)
from finagent.models.tax import InterestIncome


@pytest.fixture
def connector():
    return BankInterestConnector()


# --- Detection: pure decision logic (_is_bank_cert) --------------------------


class TestIsBankCert:
    @pytest.mark.parametrize("text", [
        "HDFC Bank Ltd\nInterest Certificate for FY 2025-26\nInterest Earned: Rs. 12,345",
        "State Bank of India\nTDS Certificate\nInterest on Fixed Deposit: Rs. 45,000",
        "ICICI Bank\nForm 16A\nCertificate under Section 203\nInterest Paid",
    ])
    def test_bank_plus_cert_keyword_is_detected(self, text):
        assert _is_bank_cert(text) is True

    def test_cert_keyword_without_bank_name_rejected(self):
        assert _is_bank_cert("Interest Certificate for FY 2025-26\nInterest Earned: Rs. 5,000") is False

    def test_bank_name_without_cert_keyword_rejected(self):
        assert _is_bank_cert("HDFC Bank\nAccount Statement\nBalance: Rs. 1,50,000") is False

    def test_empty_text_rejected(self):
        assert _is_bank_cert("") is False
        assert _is_bank_cert("   ") is False


# --- Detection: file-level routing (detect) ---------------------------------


class TestDetect:
    def test_rejects_non_pdf(self, connector, tmp_path):
        txt_file = tmp_path / "interest.txt"
        txt_file.write_text("HDFC Bank Interest Certificate")
        assert connector.detect(txt_file) is False

    def test_rejects_csv(self, connector, tmp_path):
        csv_file = tmp_path / "statement.csv"
        csv_file.write_text("date,amount\n2025-01-01,1000")
        assert connector.detect(csv_file) is False

    def test_unreadable_pdf_returns_false(self, connector, tmp_path):
        """A non-real PDF can't be read → no bank/cert markers → not detected."""
        pdf_file = tmp_path / "broken.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 not a real pdf")
        assert connector.detect(pdf_file) is False


# --- Bank-name classification: pure (_bank_name_from_text) -------------------


class TestBankNameFromText:
    @pytest.mark.parametrize("text,expected_bank", [
        ("HDFC Bank Ltd\nInterest Certificate", "HDFC Bank"),
        ("State Bank of India\nTDS Certificate", "SBI"),
        ("ICICI Bank\nForm 16A", "ICICI Bank"),
        ("Axis Bank Limited\nInterest Earned", "Axis Bank"),
        ("Kotak Mahindra Bank\nInterest Certificate", "Kotak Mahindra Bank"),
    ])
    def test_extracts_known_bank_names(self, text, expected_bank):
        assert _bank_name_from_text(text) == expected_bank

    def test_empty_text_returns_empty(self):
        assert _bank_name_from_text("") == ""

    def test_unknown_bank_returns_empty(self):
        assert _bank_name_from_text("Some Random Cooperative Society\nCertificate") == ""


# --- target_domain ----------------------------------------------------------


class TestTargetDomain:
    def test_returns_tax(self, connector):
        assert connector.target_domain() == "tax"


# --- parse(): V1 always signals manual input --------------------------------


class TestParse:
    def test_parse_returns_manual_input_flag(self, connector, tmp_path):
        pdf_file = tmp_path / "hdfc_cert.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 dummy")
        results = connector.parse(pdf_file)
        assert len(results) == 1
        result = results[0]
        assert isinstance(result, BankInterestResult)
        assert result.needs_manual_input is True
        assert result.confidence == 0.0
        assert result.tds_on_interest == 0.0

    def test_parse_returns_empty_other_income(self, connector, tmp_path):
        pdf_file = tmp_path / "sbi_cert.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 dummy")
        result = connector.parse(pdf_file)[0]
        assert result.other_income.savings_interest == 0
        assert result.other_income.fd_interest == 0
        assert result.other_income.rd_interest == 0

    def test_parse_unreadable_pdf_returns_manual_input(self, connector, tmp_path):
        """Unreadable PDF → manual input, blank bank name (no crash)."""
        pdf_file = tmp_path / "encrypted_cert.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 encrypted")
        result = connector.parse(pdf_file)[0]
        assert result.needs_manual_input is True
        assert result.bank_name == ""
        assert result.confidence == 0.0


# --- Result dataclass -------------------------------------------------------


class TestBankInterestResult:
    def test_default_values(self):
        result = BankInterestResult(other_income=InterestIncome())
        assert result.needs_manual_input is True
        assert result.confidence == 0.0
        assert result.tds_on_interest == 0.0
        assert result.bank_name == ""
        assert result.other_income.savings_interest == 0
        assert result.other_income.fd_interest == 0

    def test_custom_values(self):
        result = BankInterestResult(
            other_income=InterestIncome(savings_interest=10000, fd_interest=45000),
            tds_on_interest=4500,
            confidence=0.85,
            needs_manual_input=False,
            bank_name="HDFC Bank",
        )
        assert result.other_income.savings_interest == 10000
        assert result.other_income.fd_interest == 45000
        assert result.tds_on_interest == 4500
        assert result.confidence == 0.85
