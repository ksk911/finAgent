"""Bank interest certificate connector (V1 — detection + manual fallback).

V1 detects bank interest certificates by checking for bank-specific markers
in PDF text. Rather than extracting values automatically, it signals that the
user should provide interest values conversationally (via the tax_update_filing
MCP tool).

Actual template-based or LLM-based extraction is deferred to a future iteration.
"""
import logging
from dataclasses import dataclass
from pathlib import Path

from .base import Connector
from finagent.models.tax import InterestIncome

log = logging.getLogger("finagent.connector.bank_interest")


@dataclass
class BankInterestResult:
    """Result from bank interest certificate processing."""

    other_income: InterestIncome
    tds_on_interest: float = 0.0
    confidence: float = 0.0
    needs_manual_input: bool = True
    bank_name: str = ""


# Known Indian banks that issue interest certificates
_BANK_NAMES = [
    "hdfc bank",
    "hdfc",
    "state bank of india",
    "sbi",
    "icici bank",
    "icici",
    "axis bank",
    "axis",
    "kotak mahindra",
    "kotak",
    "punjab national bank",
    "pnb",
    "bank of baroda",
    "canara bank",
    "union bank",
    "idbi bank",
    "yes bank",
    "indusind bank",
    "federal bank",
    "bandhan bank",
    "bob",
]

# Normalized display names for detected banks
_BANK_DISPLAY_NAMES = {
    "hdfc bank": "HDFC Bank",
    "hdfc": "HDFC Bank",
    "state bank of india": "SBI",
    "sbi": "SBI",
    "icici bank": "ICICI Bank",
    "icici": "ICICI Bank",
    "axis bank": "Axis Bank",
    "axis": "Axis Bank",
    "kotak mahindra": "Kotak Mahindra Bank",
    "kotak": "Kotak Mahindra Bank",
    "punjab national bank": "PNB",
    "pnb": "PNB",
    "bank of baroda": "Bank of Baroda",
    "canara bank": "Canara Bank",
    "union bank": "Union Bank",
    "idbi bank": "IDBI Bank",
    "yes bank": "Yes Bank",
    "indusind bank": "IndusInd Bank",
    "federal bank": "Federal Bank",
    "bandhan bank": "Bandhan Bank",
    "bob": "Bank of Baroda",
}

# Keywords that indicate an interest/TDS certificate (not a regular bank statement)
_CERT_KEYWORDS = [
    "interest certificate",
    "tds certificate",
    "interest earned",
    "certificate of interest",
    "interest paid",
    "tax deducted at source",
    "form 16a",
    "form no. 16a",
    "interest on fixed deposit",
    "interest on recurring deposit",
    "interest on savings",
    "certificate under section 203",
    "interest credited",
]


class BankInterestConnector(Connector):
    """Detects bank interest certificates and signals manual input needed.

    V1 implementation: detection only. Extraction is handled conversationally
    via the tax_update_filing MCP tool.
    """

    def detect(self, file_path: Path) -> bool:
        """Check if the file is a bank interest/TDS certificate PDF.

        Detection requires:
        1. File is a PDF
        2. Contains at least one known bank name
        3. Contains at least one certificate keyword
        """
        if file_path.suffix.lower() != ".pdf":
            return False

        try:
            import pdfplumber

            with pdfplumber.open(file_path) as pdf:
                text = ""
                for page in pdf.pages[:3]:
                    page_text = page.extract_text() or ""
                    text += page_text.lower()

                if not text.strip():
                    return False

                has_bank = any(bank in text for bank in _BANK_NAMES)
                has_cert_keyword = any(kw in text for kw in _CERT_KEYWORDS)

                return has_bank and has_cert_keyword

        except Exception as e:
            log.debug(f"Could not read PDF for detection: {e}")
            # Unlike Form 16, we can't assume an unreadable PDF is a bank cert.
            # Return False — if the user knows it's a bank cert, they can provide
            # values manually via the tax_update_filing tool.
            return False

    def target_domain(self) -> str:
        return "tax"

    def parse(self, file_path: Path, password: str = "") -> list[BankInterestResult]:
        """Parse bank interest certificate.

        V1: Returns a result with needs_manual_input=True and empty OtherIncome.
        The caller (tax agent) should ask the user for values conversationally.
        """
        bank_name = self._detect_bank_name(file_path, password)

        log.info(
            f"Bank interest cert detected: {file_path.name} "
            f"(bank={bank_name or 'unknown'}). Manual input required."
        )

        return [
            BankInterestResult(
                other_income=InterestIncome(),
                tds_on_interest=0.0,
                confidence=0.0,
                needs_manual_input=True,
                bank_name=bank_name,
            )
        ]

    def _detect_bank_name(self, file_path: Path, password: str = "") -> str:
        """Try to identify the bank name from the PDF text."""
        try:
            import pdfplumber

            open_kwargs = {}
            if password:
                open_kwargs["password"] = password

            with pdfplumber.open(file_path, **open_kwargs) as pdf:
                text = ""
                for page in pdf.pages[:3]:
                    page_text = page.extract_text() or ""
                    text += page_text.lower()

                # Check each bank name, return the first match
                for bank_key in _BANK_NAMES:
                    if bank_key in text:
                        return _BANK_DISPLAY_NAMES.get(bank_key, bank_key.title())

        except Exception as e:
            log.debug(f"Could not extract bank name: {e}")

        return ""
