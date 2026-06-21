"""AIS (Annual Information Statement) connector.

Parses AIS JSON files downloaded from incometax.gov.in.
Supports both encrypted (AIS Utility export) and pre-decrypted JSON.

The AIS file format (AIS Utility v14+):
  - Encrypted: first 32 hex = IV, next 32 hex = salt, rest = base64 ciphertext
  - Key: PBKDF2-HMAC-SHA256(password, salt, iterations=1000, dkLen=32)
  - Cipher: AES-256-CBC with PKCS#7 padding
  - Password: {pan_lowercase}{middle_segment}{dob_ddmmyyyy}

Decrypted JSON structure:
  - metadata: version info
  - partA: PAN, Aadhaar (masked), name, DOB, mobile, email, address
  - partB.sections[]: tdsTcs, sft, paymentOfTaxes, demandAndRefund, other-info
  - Each section has elements[] with l1 (detail rows) and l2 (summary rows)
"""
import json
import logging
import base64
from dataclasses import dataclass, field
from pathlib import Path

from .base import Connector

log = logging.getLogger("finagent.connector.ais")


# Known middle segment for AIS utility password construction (observed June 2026)
_PASSWORD_MIDDLE = "GQ39%*g"


@dataclass
class AISSalaryEntry:
    """Salary TDS entry from AIS."""
    employer_name: str = ""
    employer_tan: str = ""
    amount_paid: float = 0.0
    tds_deducted: float = 0.0


@dataclass
class AISInterestEntry:
    """Interest income entry from AIS."""
    payer_name: str = ""
    payer_tan: str = ""
    interest_amount: float = 0.0
    tds_deducted: float = 0.0
    type: str = "savings"  # savings | fd | rd


@dataclass
class AISDividendEntry:
    """Dividend income entry from AIS."""
    payer_name: str = ""
    amount: float = 0.0
    tds_deducted: float = 0.0


@dataclass
class AISCapitalGainsEntry:
    """Capital gains entry from AIS."""
    type: str = "equity"  # equity | mf | property
    sale_value: float = 0.0
    purchase_value: float = 0.0
    gain: float = 0.0


@dataclass
class AISOtherEntry:
    """Other income entry from AIS."""
    category: str = ""
    payer_name: str = ""
    amount: float = 0.0
    tds: float = 0.0


@dataclass
class AISData:
    """Complete parsed AIS data."""
    # PAN holder info (from partA)
    pan: str = ""
    aadhaar: str = ""  # masked Aadhaar from AIS (e.g. "XXXX XXXX 1234")
    name: str = ""
    dob: str = ""  # DD/MM/YYYY format
    mobile: str = ""
    email: str = ""
    address: str = ""
    assessment_year: str = ""

    # Parsed entries
    salary_entries: list[AISSalaryEntry] = field(default_factory=list)
    interest_entries: list[AISInterestEntry] = field(default_factory=list)
    dividend_entries: list[AISDividendEntry] = field(default_factory=list)
    capital_gains_entries: list[AISCapitalGainsEntry] = field(default_factory=list)
    other_entries: list[AISOtherEntry] = field(default_factory=list)

    # Advance/self-assessment tax paid
    advance_tax_paid: float = 0.0
    self_assessment_tax_paid: float = 0.0

    # Totals
    total_tds_reported: float = 0.0


@dataclass
class AISResult:
    """Result from AIS parsing."""
    ais_data: AISData
    confidence: float = 0.0


def _parse_amount(val: str | float | int | None) -> float:
    """Parse Indian-formatted amount string to float."""
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    # Remove commas and whitespace, handle trailing .00
    cleaned = str(val).replace(",", "").replace(" ", "").strip()
    if not cleaned or cleaned == "0":
        return 0.0
    try:
        return float(cleaned)
    except (ValueError, TypeError):
        return 0.0


def _extract_name_from_source(source_str: str) -> str:
    """Extract entity name from AIS source string like 'ICICI BANK LIMITED (AAACI1195H.AB286)'."""
    if "(" in source_str:
        return source_str[:source_str.rfind("(")].strip()
    return source_str.strip()


def _decrypt_ais_content(encrypted_content: str, password: str) -> str:
    """Decrypt AIS encrypted content using PBKDF2 + AES-CBC.

    Format: first 32 hex = 16-byte IV, next 32 hex = 16-byte salt, rest = base64 ciphertext.
    """
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives import padding, hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.backends import default_backend

    content = encrypted_content.strip()

    # Handle JSON-string-wrapped content
    if content.startswith('"') and content.endswith('"'):
        content = json.loads(content)

    if len(content) < 64:
        raise ValueError("Encrypted AIS content too short (expected IV + salt + ciphertext)")

    iv_hex = content[:32]
    salt_hex = content[32:64]
    ciphertext_part = content[64:]

    iv = bytes.fromhex(iv_hex)
    salt = bytes.fromhex(salt_hex)

    # Ciphertext: try base64 first, then hex
    try:
        ciphertext = base64.b64decode(ciphertext_part, validate=True)
    except Exception:
        ciphertext = bytes.fromhex(ciphertext_part)

    # Derive key via PBKDF2
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=1000,
        backend=default_backend(),
    )
    key = kdf.derive(password.encode("utf-8"))

    # Decrypt AES-CBC
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv), backend=default_backend())
    decryptor = cipher.decryptor()
    padded = decryptor.update(ciphertext) + decryptor.finalize()

    # Remove PKCS#7 padding
    unpadder = padding.PKCS7(128).unpadder()
    plaintext = unpadder.update(padded) + unpadder.finalize()

    return plaintext.decode("utf-8")


def _build_password_candidates(pan: str, dob: str, password_middle: str | None = None) -> list[str]:
    """Build password candidates from PAN and DOB."""
    lower_pan = pan.lower()
    upper_pan = pan.upper()

    candidates = []
    seen = set()

    def add(candidate: str):
        if candidate not in seen:
            seen.add(candidate)
            candidates.append(candidate)

    if password_middle is not None:
        add(f"{lower_pan}{password_middle}{dob}")
        return candidates

    # Standard AIS utility password format
    add(f"{lower_pan}{_PASSWORD_MIDDLE}{dob}")
    add(f"{lower_pan}{dob}")
    add(f"{upper_pan}{dob}")

    return candidates


def decrypt_ais_file(
    file_path: Path,
    pan: str,
    dob: str,
    password: str | None = None,
    password_middle: str | None = None,
) -> dict:
    """Decrypt an AIS file and return parsed JSON.

    Args:
        file_path: Path to encrypted AIS JSON file.
        pan: User's PAN (e.g. 'ABCPD1234E').
        dob: Date of birth in ddmmyyyy format (e.g. '17041996').
        password: Full password (if known). Bypasses PAN+DOB construction.
        password_middle: Custom middle segment between PAN and DOB.

    Returns:
        Parsed JSON dict.

    Raises:
        ValueError: If decryption fails or result is not valid JSON.
    """
    content = file_path.read_text(encoding="utf-8").strip()

    if password:
        candidates = [password]
    else:
        candidates = _build_password_candidates(pan, dob, password_middle)

    last_error: Exception | None = None
    for candidate in candidates:
        try:
            plaintext = _decrypt_ais_content(content, candidate)
            data = json.loads(plaintext)
            log.info(f"AIS decrypted successfully with password variant")
            return data
        except Exception as exc:
            last_error = exc

    raise ValueError(
        "AIS decryption failed. Check PAN and DOB. "
        "The password format may have changed — try passing --password directly."
    ) from last_error


def _get_section_by_key(data: dict, section_key: str) -> dict | None:
    """Find a partB section by its sectionKey."""
    sections = data.get("partB", {}).get("sections", [])
    for section in sections:
        if section.get("sectionKey") == section_key:
            return section
    return None


def _parse_tds_section(data: dict, ais_data: AISData) -> None:
    """Parse TDS/TCS section (sectionKey: tdsTcs).

    Extracts salary TDS, dividend TDS, interest TDS, and other TDS entries.
    """
    section = _get_section_by_key(data, "tdsTcs")
    if not section:
        return

    for elem in section.get("elements", []):
        title = elem.get("title", "")
        info_src_id = elem.get("infoSrcId", "")  # TAN of deductor

        # Get l2 summary for amounts and source name
        l2 = elem.get("l2", {})
        l2_rows = l2.get("columnData", []) if isinstance(l2, dict) else []

        # l2 row format: [category, code, description, source_name, count, amount, catCode, derivedAmt, qualifiesFor]
        total_amount = 0.0
        total_tds = 0.0
        source_name = ""

        if l2_rows:
            row = l2_rows[0]
            source_name = _extract_name_from_source(row[3]) if len(row) > 3 else ""
            total_amount = _parse_amount(row[5]) if len(row) > 5 else 0.0

        # Get l1 detail rows for TDS amounts
        l1 = elem.get("l1", {})
        l1_rows = l1.get("columnData", []) if isinstance(l1, dict) else []

        # l1 row format: [tsnId, quarter, transactionDate, amtPaid, amountDeducted, amountDeposited, status, ...]
        for row in l1_rows:
            if len(row) > 4:
                tds_val = _parse_amount(row[4])  # amountDeducted
                total_tds += tds_val

        if title == "Salary":
            entry = AISSalaryEntry(
                employer_name=source_name,
                employer_tan=info_src_id,
                amount_paid=total_amount,
                tds_deducted=total_tds,
            )
            ais_data.salary_entries.append(entry)
            ais_data.total_tds_reported += total_tds

        elif title == "Dividend":
            entry = AISDividendEntry(
                payer_name=source_name,
                amount=total_amount,
                tds_deducted=total_tds,
            )
            ais_data.dividend_entries.append(entry)
            ais_data.total_tds_reported += total_tds

        else:
            # Other TDS entries (interest on securities, rent, foreign remittance, etc.)
            entry = AISOtherEntry(
                category=title,
                payer_name=source_name,
                amount=total_amount,
                tds=total_tds,
            )
            ais_data.other_entries.append(entry)
            ais_data.total_tds_reported += total_tds


def _parse_sft_section(data: dict, ais_data: AISData) -> None:
    """Parse SFT section (sectionKey: sft).

    Extracts interest income, dividends, and capital gains from SFT reports.
    """
    section = _get_section_by_key(data, "sft")
    if not section:
        return

    for elem in section.get("elements", []):
        title = elem.get("title", "")
        info_src_id = elem.get("infoSrcId", "")

        # l2 summary row
        l2 = elem.get("l2", {})
        l2_rows = l2.get("columnData", []) if isinstance(l2, dict) else []

        source_name = ""
        total_amount = 0.0
        cat_code = ""

        if l2_rows:
            row = l2_rows[0]
            source_name = _extract_name_from_source(row[3]) if len(row) > 3 else ""
            total_amount = _parse_amount(row[5]) if len(row) > 5 else 0.0
            cat_code = row[6] if len(row) > 6 else ""

        if title == "Interest from savings bank":
            entry = AISInterestEntry(
                payer_name=source_name,
                payer_tan=info_src_id,
                interest_amount=total_amount,
                tds_deducted=0.0,
                type="savings",
            )
            ais_data.interest_entries.append(entry)

        elif title in ("Interest from deposit", "Interest from others"):
            int_type = "fd" if "deposit" in title.lower() else "rd"
            entry = AISInterestEntry(
                payer_name=source_name,
                payer_tan=info_src_id,
                interest_amount=total_amount,
                tds_deducted=0.0,
                type=int_type,
            )
            ais_data.interest_entries.append(entry)

        elif title == "Dividend":
            entry = AISDividendEntry(
                payer_name=source_name,
                amount=total_amount,
                tds_deducted=0.0,  # SFT dividends don't include TDS (that's in tdsTcs)
            )
            ais_data.dividend_entries.append(entry)

        elif title in ("Sale of securities and units of mutual fund",
                       "Sale of securities and units of mutual funds"):
            # Parse l1 transaction-level details for capital gains
            l1 = elem.get("l1", {})
            l1_rows = l1.get("columnData", []) if isinstance(l1, dict) else []
            l1_labels = []
            if isinstance(l1, dict):
                raw_labels = l1.get("columnLabel", [])
                l1_labels = [
                    c.get("field") if isinstance(c, dict) else c
                    for c in raw_labels
                ]

            for row in l1_rows:
                row_dict = dict(zip(l1_labels, row)) if l1_labels else {}
                sale_value = _parse_amount(row_dict.get("salesConsideration", 0))
                cost = _parse_amount(row_dict.get("costOfAcquisition", 0))
                gain = sale_value - cost

                # Determine type from securityClass
                security_class = row_dict.get("securityClass", "").lower()
                if "mutual fund" in security_class or "other units" in security_class:
                    cg_type = "mf"
                elif "equity" in security_class or "share" in security_class:
                    cg_type = "equity"
                elif "property" in security_class or "immovable" in security_class:
                    cg_type = "property"
                else:
                    cg_type = "equity"

                entry = AISCapitalGainsEntry(
                    type=cg_type,
                    sale_value=sale_value,
                    purchase_value=cost,
                    gain=gain,
                )
                ais_data.capital_gains_entries.append(entry)

        elif title in ("Purchase of securities and units of mutual funds",
                       "Purchase of securities and units of mutual fund"):
            # Purchase transactions — not income, skip for tax purposes
            pass

        else:
            # Other SFT entries
            if total_amount > 0:
                entry = AISOtherEntry(
                    category=title,
                    payer_name=source_name,
                    amount=total_amount,
                    tds=0.0,
                )
                ais_data.other_entries.append(entry)


def _parse_payment_of_taxes(data: dict, ais_data: AISData) -> None:
    """Parse payment of taxes section (advance tax, self-assessment tax)."""
    section = _get_section_by_key(data, "paymentOfTaxes")
    if not section:
        return

    for elem in section.get("elements", []):
        col_data = elem.get("columnData", [])
        # Row format: [FY, majorHead, minorHead, tax, surcharge, cess, others, total, ...]
        for row in col_data:
            if len(row) < 8:
                continue
            minor_head = row[2] if len(row) > 2 else ""
            total = _parse_amount(row[7]) if len(row) > 7 else 0.0

            if "advance" in minor_head.lower():
                ais_data.advance_tax_paid += total
            elif "self assessment" in minor_head.lower():
                ais_data.self_assessment_tax_paid += total


def _parse_other_info(data: dict, ais_data: AISData) -> None:
    """Parse other-info section for detailed salary breakdown (Annexure II)."""
    section = _get_section_by_key(data, "other-info")
    if not section:
        return

    for elem in section.get("elements", []):
        title = elem.get("title", "")

        if title == "Salary":
            # Contains detailed salary breakdown from Annexure II
            # l1 has grossSalary171, valueOfPerquisites172, profitsInLieuOfSalary173
            l1 = elem.get("l1", {})
            l1_rows = l1.get("columnData", []) if isinstance(l1, dict) else []
            l1_labels = []
            if isinstance(l1, dict):
                raw_labels = l1.get("columnLabel", [])
                l1_labels = [
                    c.get("field") if isinstance(c, dict) else c
                    for c in raw_labels
                ]

            for row in l1_rows:
                row_dict = dict(zip(l1_labels, row)) if l1_labels else {}

                # Update salary entries with detailed breakdown if we find the matching employer
                info_src_id = ""
                # TAN is typically at a fixed position after the standard fields
                for val in row[len(l1_labels):]:
                    if val and isinstance(val, str) and len(val) == 10 and val[4].isdigit():
                        info_src_id = val
                        break

                if info_src_id:
                    # Check if we already have this employer from TDS section
                    for sal_entry in ais_data.salary_entries:
                        if sal_entry.employer_tan == info_src_id:
                            # Already captured from TDS section — no update needed
                            break


def parse_ais_json(data: dict) -> AISData:
    """Parse a decrypted AIS JSON dict into structured AISData.

    Args:
        data: Decrypted AIS JSON (with keys: metadata, header, partA, partB, etc.)

    Returns:
        Populated AISData dataclass.
    """
    ais_data = AISData()

    # Extract personal info from partA
    # partA.columnData layout (incometax.gov.in AIS Utility v14+):
    # [0] PAN, [1] Aadhaar (masked), [2] Name, [3] DOB (DD/MM/YYYY),
    # [4] Mobile, [5] Email, [6] Address
    part_a = data.get("partA", {})
    column_data = part_a.get("columnData", [])
    if column_data:
        ais_data.pan = column_data[0] if len(column_data) > 0 else ""
        ais_data.aadhaar = column_data[1] if len(column_data) > 1 else ""
        ais_data.name = column_data[2] if len(column_data) > 2 else ""
        ais_data.dob = column_data[3] if len(column_data) > 3 else ""
        ais_data.mobile = column_data[4] if len(column_data) > 4 else ""
        ais_data.email = column_data[5] if len(column_data) > 5 else ""
        ais_data.address = column_data[6] if len(column_data) > 6 else ""

    # Determine assessment year from metadata or filename context
    metadata = data.get("metadata", {})
    # AIS doesn't explicitly have AY in metadata, but the file is downloaded per FY
    # We'll set it based on context when available

    # Parse each section
    _parse_tds_section(data, ais_data)
    _parse_sft_section(data, ais_data)
    _parse_payment_of_taxes(data, ais_data)
    _parse_other_info(data, ais_data)

    log.info(
        f"AIS parsed: salary_entries={len(ais_data.salary_entries)}, "
        f"interest={len(ais_data.interest_entries)}, "
        f"dividends={len(ais_data.dividend_entries)}, "
        f"capital_gains={len(ais_data.capital_gains_entries)}, "
        f"other={len(ais_data.other_entries)}, "
        f"total_tds=₹{ais_data.total_tds_reported:,.0f}"
    )

    return ais_data


class AISConnector(Connector):
    """Detects and parses AIS JSON files from incometax.gov.in.

    Supports:
    - Pre-decrypted AIS JSON files (direct parse)
    - Encrypted AIS Utility exports (requires PAN + DOB for decryption)

    Rejects PDFs with a clear error message.
    """

    def detect(self, file_path: Path) -> bool:
        """Check if file is an AIS JSON (encrypted or decrypted).

        Detection:
        - Must be a .json file (rejects PDFs)
        - Either contains AIS JSON structure (decrypted) OR
        - Starts with 64 hex characters (encrypted AIS format)
        """
        if file_path.suffix.lower() == ".pdf":
            return False

        if file_path.suffix.lower() != ".json":
            return False

        try:
            content = file_path.read_text(encoding="utf-8").strip()
        except Exception:
            return False

        if not content:
            return False

        # Check if it's already decrypted JSON
        if content.startswith("{"):
            try:
                data = json.loads(content)
                # AIS v14+ has partB.sections structure
                if "partB" in data and "sections" in data.get("partB", {}):
                    return True
                # Older format detection
                if "ais_data" in data or "data" in data:
                    return True
                return False
            except json.JSONDecodeError:
                return False

        # Check if it's encrypted (starts with hex chars for IV + salt)
        if len(content) >= 64:
            try:
                bytes.fromhex(content[:64])
                # Looks like encrypted AIS (64 hex = IV + salt, then ciphertext)
                return True
            except ValueError:
                pass

        return False

    def target_domain(self) -> str:
        return "tax"

    def parse(self, file_path: Path, password: str = "") -> list[AISResult]:
        """Parse AIS JSON file into structured AISData.

        Args:
            file_path: Path to AIS JSON file (encrypted or decrypted).
            password: For encrypted files, the full decryption password.
                      Format: {pan_lowercase}{middle}{dob_ddmmyyyy}
                      If empty and file is encrypted, raises ValueError with instructions.

        Returns:
            List containing single AISResult with parsed data.

        Raises:
            ValueError: If file is a PDF, encrypted without password, or unparseable.
        """
        if file_path.suffix.lower() == ".pdf":
            raise ValueError(
                "AIS must be in JSON format. "
                "Please download the AIS as JSON from incometax.gov.in "
                "(AIS Utility → Download → JSON format)."
            )

        content = file_path.read_text(encoding="utf-8").strip()

        # Handle JSON-string-wrapped content
        if content.startswith('"') and content.endswith('"'):
            content = json.loads(content)

        # Try parsing as decrypted JSON first
        if content.startswith("{"):
            try:
                data = json.loads(content)
                ais_data = parse_ais_json(data)
                self._validate_ais_data(ais_data)
                confidence = self._compute_confidence(ais_data)
                return [AISResult(ais_data=ais_data, confidence=confidence)]
            except json.JSONDecodeError:
                pass

        # File is encrypted — need password
        if not password:
            raise ValueError(
                "This AIS file is encrypted. Please provide the decryption password. "
                "The password is typically: {pan_lowercase}GQ39%*g{dob_ddmmyyyy} "
                "(e.g., abcpd1234e" + _PASSWORD_MIDDLE + "17041996)."
            )

        # Decrypt and parse
        try:
            plaintext = _decrypt_ais_content(content, password)
            data = json.loads(plaintext)
        except Exception as e:
            raise ValueError(
                f"AIS decryption failed: {e}. "
                "Check that the password is correct. Format: "
                "{pan_lowercase}GQ39%*g{dob_ddmmyyyy}"
            ) from e

        ais_data = parse_ais_json(data)
        confidence = self._compute_confidence(ais_data)

        log.info(
            f"AIS parsed from encrypted file: {file_path.name}, "
            f"confidence={confidence:.2f}"
        )

        return [AISResult(ais_data=ais_data, confidence=confidence)]

    def parse_with_credentials(
        self,
        file_path: Path,
        pan: str,
        dob: str,
        password: str | None = None,
        password_middle: str | None = None,
    ) -> list[AISResult]:
        """Parse encrypted AIS with PAN + DOB for password construction.

        This is the preferred method for encrypted AIS files.

        Args:
            file_path: Path to encrypted AIS JSON.
            pan: User's PAN (e.g. 'ABCPD1234E').
            dob: Date of birth in ddmmyyyy format (e.g. '17041996').
            password: Optional full password (bypasses construction).
            password_middle: Optional custom middle segment.

        Returns:
            List containing single AISResult.
        """
        if file_path.suffix.lower() == ".pdf":
            raise ValueError(
                "AIS must be in JSON format. "
                "Please download the AIS as JSON from incometax.gov.in."
            )

        content = file_path.read_text(encoding="utf-8").strip()

        # If already decrypted JSON, parse directly
        raw = content
        if raw.startswith('"') and raw.endswith('"'):
            raw = json.loads(raw)
        if raw.startswith("{"):
            try:
                data = json.loads(raw)
                if "partB" in data:
                    ais_data = parse_ais_json(data)
                    self._validate_ais_data(ais_data)
                    confidence = self._compute_confidence(ais_data)
                    return [AISResult(ais_data=ais_data, confidence=confidence)]
            except json.JSONDecodeError:
                pass

        # Build password candidates and try decryption
        if password:
            candidates = [password]
        else:
            candidates = _build_password_candidates(pan, dob, password_middle)

        last_error: Exception | None = None
        for candidate in candidates:
            try:
                plaintext = _decrypt_ais_content(content, candidate)
                data = json.loads(plaintext)
                ais_data = parse_ais_json(data)
                confidence = self._compute_confidence(ais_data)
                log.info(f"AIS decrypted and parsed: confidence={confidence:.2f}")
                return [AISResult(ais_data=ais_data, confidence=confidence)]
            except Exception as exc:
                last_error = exc

        raise ValueError(
            f"AIS decryption failed with all password variants. "
            f"Last error: {last_error}. "
            f"Try providing the full password directly."
        ) from last_error

    def _compute_confidence(self, ais_data: AISData) -> float:
        """Compute confidence score based on data completeness."""
        score = 0.55  # Base confidence for valid AIS parse

        # Has salary data
        if ais_data.salary_entries:
            score += 0.08

        # Has TDS data
        if ais_data.total_tds_reported > 0:
            score += 0.08

        # Has interest or dividend data
        if ais_data.interest_entries or ais_data.dividend_entries:
            score += 0.08

        # Has PAN extracted
        if ais_data.pan:
            score += 0.08

        # Has meaningful total amount
        total_income = (
            sum(e.amount_paid for e in ais_data.salary_entries)
            + sum(e.interest_amount for e in ais_data.interest_entries)
            + sum(e.amount for e in ais_data.dividend_entries)
        )
        if total_income > 0:
            score += 0.08

        return round(min(score, 0.95), 2)

    def _validate_ais_data(self, ais_data: AISData) -> None:
        """Raise ValueError if parsed AIS has no meaningful data.

        Prevents saving garbage JSON that happens to parse without errors
        but contains no actual tax information.
        """
        has_data = (
            ais_data.salary_entries
            or ais_data.interest_entries
            or ais_data.dividend_entries
            or ais_data.capital_gains_entries
            or ais_data.other_entries
            or ais_data.total_tds_reported > 0
            or ais_data.advance_tax_paid > 0
        )
        if not has_data:
            raise ValueError(
                "AIS file was parsed but contains no income or TDS data. "
                "This may mean the file is encrypted and needs a valid password "
                "(PAN + DOB), or it is not a valid AIS file from the income tax portal."
            )
