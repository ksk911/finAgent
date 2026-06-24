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


# --- Pure helpers (no I/O) — directly unit-testable with text strings --------


def _extract_pdf_text(file_path: Path, password: str = "") -> str:
    """Return the first-3-pages text (lowercased), or '' if the PDF can't be read.

    The single function that touches pdfplumber, so the decision logic below
    stays pure and testable without mocking the PDF library.
    """
    try:
        import pdfplumber

        open_kwargs = {"password": password} if password else {}
        with pdfplumber.open(file_path, **open_kwargs) as pdf:
            return "".join((page.extract_text() or "") for page in pdf.pages[:3]).lower()
    except Exception as e:
        log.debug(f"Could not read PDF: {e}")
        return ""


def _is_bank_cert(text: str) -> bool:
    """Pure: the text names a known bank AND has an interest/TDS certificate keyword."""
    t = text.lower()
    if not t.strip():
        return False
    has_bank = any(bank in t for bank in _BANK_NAMES)
    has_cert = any(kw in t for kw in _CERT_KEYWORDS)
    return has_bank and has_cert


def _bank_name_from_text(text: str) -> str:
    """Pure: display name of the first matching bank in the text, else ''."""
    t = text.lower()
    for bank_key in _BANK_NAMES:
        if bank_key in t:
            return _BANK_DISPLAY_NAMES.get(bank_key, bank_key.title())
    return ""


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
        # Unlike Form 16, an unreadable PDF is NOT assumed to be a bank cert —
        # _extract_pdf_text returns '' on failure and _is_bank_cert → False.
        return _is_bank_cert(_extract_pdf_text(file_path))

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
        """Identify the bank name from the PDF text ('' if unreadable/unknown)."""
        return _bank_name_from_text(_extract_pdf_text(file_path, password))

        return ""
