"""Tests for BankInterestConnector — detection, bank name extraction, and manual fallback."""
import sys
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock

# Create a mock pdfplumber module so patch targets resolve correctly
mock_pdfplumber = MagicMock()
sys.modules.setdefault("pdfplumber", mock_pdfplumber)

from finagent.connectors.bank_interest import (
    BankInterestConnector,
    BankInterestResult,
    _BANK_NAMES,
    _CERT_KEYWORDS,
)
from finagent.models.tax import OtherIncome


# --- Fixtures ---


@pytest.fixture
def connector():
    return BankInterestConnector()


def _mock_pdf_with_text(text: str):
    """Create a mock pdfplumber PDF context manager that returns given text."""
    mock_page = MagicMock()
    mock_page.extract_text.return_value = text

    mock_pdf = MagicMock()
    mock_pdf.pages = [mock_page]
    mock_pdf.__enter__ = MagicMock(return_value=mock_pdf)
    mock_pdf.__exit__ = MagicMock(return_value=False)
    return mock_pdf


# --- Detection Tests ---


class TestDetection:
    def test_rejects_non_pdf(self, connector, tmp_path):
        """Non-PDF files are never detected as bank certs."""
        txt_file = tmp_path / "interest.txt"
        txt_file.write_text("HDFC Bank Interest Certificate")
        assert connector.detect(txt_file) is False

    def test_rejects_csv(self, connector, tmp_path):
        csv_file = tmp_path / "statement.csv"
        csv_file.write_text("date,amount\n2025-01-01,1000")
        assert connector.detect(csv_file) is False

    def test_detects_hdfc_interest_cert(self, connector, tmp_path):
        """PDF with HDFC bank name + interest certificate keyword → detected."""
        pdf_file = tmp_path / "hdfc_cert.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 dummy")

        mock_pdf = _mock_pdf_with_text(
            "HDFC Bank Ltd\nInterest Certificate for FY 2025-26\n"
            "Savings Account Interest Earned: Rs. 12,345"
        )

        mock_pdfplumber.open.return_value = mock_pdf
        assert connector.detect(pdf_file) is True

    def test_detects_sbi_tds_cert(self, connector, tmp_path):
        """PDF with SBI + TDS certificate keyword → detected."""
        pdf_file = tmp_path / "sbi_tds.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 dummy")

        mock_pdf = _mock_pdf_with_text(
            "State Bank of India\nTDS Certificate\n"
            "Interest on Fixed Deposit: Rs. 45,000\n"
            "TDS Deducted: Rs. 4,500"
        )

        mock_pdfplumber.open.return_value = mock_pdf
        assert connector.detect(pdf_file) is True

    def test_detects_icici_form16a(self, connector, tmp_path):
        """PDF with ICICI + Form 16A keyword → detected."""
        pdf_file = tmp_path / "icici_16a.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 dummy")

        mock_pdf = _mock_pdf_with_text(
            "ICICI Bank\nForm 16A\nCertificate under Section 203\n"
            "Interest Paid on Recurring Deposit"
        )

        mock_pdfplumber.open.return_value = mock_pdf
        assert connector.detect(pdf_file) is True

    def test_rejects_pdf_without_bank_name(self, connector, tmp_path):
        """PDF with certificate keywords but no bank name → not detected."""
        pdf_file = tmp_path / "generic.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 dummy")

        mock_pdf = _mock_pdf_with_text(
            "Interest Certificate for FY 2025-26\n"
            "Interest Earned: Rs. 5,000"
        )

        mock_pdfplumber.open.return_value = mock_pdf
        assert connector.detect(pdf_file) is False

    def test_rejects_pdf_without_cert_keywords(self, connector, tmp_path):
        """PDF with bank name but no certificate keywords → not detected (probably a statement)."""
        pdf_file = tmp_path / "statement.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 dummy")

        mock_pdf = _mock_pdf_with_text(
            "HDFC Bank\nAccount Statement\n"
            "Date: 01-Jan-2025\nBalance: Rs. 1,50,000"
        )

        mock_pdfplumber.open.return_value = mock_pdf
        assert connector.detect(pdf_file) is False

    def test_rejects_empty_pdf(self, connector, tmp_path):
        """PDF with no extractable text → not detected."""
        pdf_file = tmp_path / "empty.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 dummy")

        mock_pdf = _mock_pdf_with_text("")

        mock_pdfplumber.open.return_value = mock_pdf
        assert connector.detect(pdf_file) is False

    def test_password_protected_pdf_returns_false(self, connector, tmp_path):
        """Unreadable (password-protected) PDF returns False for detection."""
        pdf_file = tmp_path / "encrypted.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 encrypted content")

        mock_pdfplumber.open.side_effect = Exception("File is encrypted")
        assert connector.detect(pdf_file) is False
        mock_pdfplumber.open.side_effect = None


# --- target_domain Tests ---


class TestTargetDomain:
    def test_returns_tax(self, connector):
        assert connector.target_domain() == "tax"


# --- Parse Tests ---


class TestParse:
    def test_parse_returns_result_with_manual_input_flag(self, connector, tmp_path):
        """parse() always returns needs_manual_input=True in V1."""
        pdf_file = tmp_path / "hdfc_cert.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 dummy")

        mock_pdf = _mock_pdf_with_text(
            "HDFC Bank\nInterest Certificate\nInterest Earned: Rs. 12,345"
        )

        mock_pdfplumber.open.return_value = mock_pdf
        results = connector.parse(pdf_file)

        assert len(results) == 1
        result = results[0]
        assert isinstance(result, BankInterestResult)
        assert result.needs_manual_input is True
        assert result.confidence == 0.0
        assert result.tds_on_interest == 0.0

    def test_parse_returns_empty_other_income(self, connector, tmp_path):
        """parse() returns zeroed OtherIncome (user provides values manually)."""
        pdf_file = tmp_path / "sbi_cert.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 dummy")

        mock_pdf = _mock_pdf_with_text(
            "State Bank of India\nInterest Certificate\nFD Interest: Rs. 45,000"
        )

        mock_pdfplumber.open.return_value = mock_pdf
        results = connector.parse(pdf_file)

        result = results[0]
        assert result.other_income.savings_interest == 0
        assert result.other_income.fd_interest == 0
        assert result.other_income.rd_interest == 0
        assert result.other_income.dividend_income == 0

    def test_parse_extracts_bank_name(self, connector, tmp_path):
        """parse() identifies the bank name from the PDF text."""
        pdf_file = tmp_path / "axis_cert.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 dummy")

        mock_pdf = _mock_pdf_with_text(
            "Axis Bank\nInterest Certificate for FY 2025-26\n"
            "Savings Interest Paid: Rs. 8,500"
        )

        mock_pdfplumber.open.return_value = mock_pdf
        results = connector.parse(pdf_file)

        assert results[0].bank_name == "Axis Bank"

    def test_parse_password_protected_returns_manual_input(self, connector, tmp_path):
        """Password-protected PDF that fails → still returns needs_manual_input=True."""
        pdf_file = tmp_path / "encrypted_cert.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 encrypted")

        mock_pdfplumber.open.side_effect = Exception("File is encrypted")
        results = connector.parse(pdf_file)
        mock_pdfplumber.open.side_effect = None

        assert len(results) == 1
        result = results[0]
        assert result.needs_manual_input is True
        assert result.bank_name == ""
        assert result.confidence == 0.0

    def test_parse_with_password_extracts_bank_name(self, connector, tmp_path):
        """When password is provided and PDF opens, bank name is extracted."""
        pdf_file = tmp_path / "kotak_cert.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 dummy")

        mock_pdf = _mock_pdf_with_text(
            "Kotak Mahindra Bank\nTDS Certificate\n"
            "Interest on Fixed Deposit: Rs. 65,000\nTDS: Rs. 6,500"
        )

        mock_pdfplumber.open.return_value = mock_pdf
        results = connector.parse(pdf_file, password="secret123")

        assert results[0].bank_name == "Kotak Mahindra Bank"
        assert results[0].needs_manual_input is True


# --- Bank Name Extraction Tests ---


class TestBankNameExtraction:
    @pytest.mark.parametrize(
        "text,expected_bank",
        [
            ("HDFC Bank Ltd\nInterest Certificate", "HDFC Bank"),
            ("State Bank of India\nTDS Certificate", "SBI"),
            ("ICICI Bank\nForm 16A", "ICICI Bank"),
            ("Axis Bank Limited\nInterest Earned", "Axis Bank"),
            ("Kotak Mahindra Bank\nInterest Certificate", "Kotak Mahindra Bank"),
        ],
    )
    def test_extracts_known_bank_names(self, connector, tmp_path, text, expected_bank):
        """Bank name is correctly extracted and normalized."""
        pdf_file = tmp_path / "cert.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 dummy")

        mock_pdf = _mock_pdf_with_text(text)
        mock_pdfplumber.open.return_value = mock_pdf

        results = connector.parse(pdf_file)
        assert results[0].bank_name == expected_bank

    def test_returns_empty_for_unreadable_pdf(self, connector, tmp_path):
        """If PDF can't be read, bank_name is empty string."""
        pdf_file = tmp_path / "broken.pdf"
        pdf_file.write_bytes(b"%PDF broken")

        mock_pdfplumber.open.side_effect = Exception("Cannot open")
        results = connector.parse(pdf_file)
        mock_pdfplumber.open.side_effect = None

        assert results[0].bank_name == ""


# --- Result Dataclass Tests ---


class TestBankInterestResult:
    def test_default_values(self):
        result = BankInterestResult(other_income=OtherIncome())
        assert result.needs_manual_input is True
        assert result.confidence == 0.0
        assert result.tds_on_interest == 0.0
        assert result.bank_name == ""
        assert result.other_income.savings_interest == 0
        assert result.other_income.fd_interest == 0

    def test_custom_values(self):
        result = BankInterestResult(
            other_income=OtherIncome(savings_interest=10000, fd_interest=45000),
            tds_on_interest=4500,
            confidence=0.85,
            needs_manual_input=False,
            bank_name="HDFC Bank",
        )
        assert result.other_income.savings_interest == 10000
        assert result.other_income.fd_interest == 45000
        assert result.tds_on_interest == 4500
        assert result.confidence == 0.85
        assert result.needs_manual_input is False
        assert result.bank_name == "HDFC Bank"
