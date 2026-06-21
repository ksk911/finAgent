"""Generic document parser — PDF and XLSX extraction without domain knowledge.

Extracts raw text and tables from PDFs and sheet data from XLSX files
into a flat JSON structure keyed by filename. No formula evaluation,
no tax-specific parsing — just raw content extraction for the agent.
"""

from __future__ import annotations

import io
import json
import logging
from pathlib import Path
from typing import Any

log = logging.getLogger("finagent.connectors.generic_document")


# ── PDF ──────────────────────────────────────────────────────────────────────

def parse_pdf(filepath: Path, password: str | None = None) -> dict[str, Any]:
    """Extract text and tables from a PDF file.

    Uses pypdf for metadata/page-count + password handling, pdfplumber
    for text/table extraction. When no password is given and the file is
    encrypted, we try an empty password first (many bank/interest certs
    use blank passwords), then fall back to asking the user.
    """
    from pypdf import PdfReader
    from pypdf.errors import FileNotDecryptedError

    result: dict[str, Any] = {
        "filename": filepath.name,
        "type": "pdf",
        "pages": 0,
        "text": "",
        "tables": [],
        "metadata": {},
    }

    # --- pypdf: page count, metadata, password handling ---
    pypdf_failed = False
    is_encrypted = False
    try:
        reader = PdfReader(str(filepath))
        is_encrypted = reader.is_encrypted
        if is_encrypted:
            if password is not None:
                ok = reader.decrypt(password)
                if not ok:
                    return {"filename": filepath.name, "type": "pdf",
                            "error": f"Incorrect password for '{filepath.name}'"}
            else:
                # No password given — try empty string first
                try:
                    reader.decrypt("")
                except Exception:
                    pass  # Will try pdfplumber below, then error if both fail

        # Only read pages/metadata if decryption succeeded
        try:
            result["pages"] = len(reader.pages)
            if reader.metadata:
                result["metadata"] = {k: str(v) for k, v in (reader.metadata or {}).items() if v}
        except (FileNotDecryptedError, Exception):
            pypdf_failed = True
    except FileNotDecryptedError:
        pypdf_failed = True
        is_encrypted = True
    except ImportError:
        log.warning("pypdf not installed")
        pypdf_failed = True
    except Exception as exc:
        log.warning("pypdf error: %s", exc)
        pypdf_failed = True

    # --- pdfplumber: text + tables ---
    pdfplumber_failed = False
    try:
        import pdfplumber

        all_text: list[str] = []
        all_tables: list[dict] = []

        # For encrypted PDFs with no explicit password, try empty string
        pwd_to_try = password if password is not None else ("" if is_encrypted else None)
        with pdfplumber.open(str(filepath), password=pwd_to_try) as pdf:
            for i, page in enumerate(pdf.pages, 1):
                text = page.extract_text()
                if text:
                    all_text.append(f"--- Page {i} ---\n{text}")

                tables = page.extract_tables()
                for j, table in enumerate(tables):
                    if table and len(table) > 0:
                        cleaned = [
                            [cell.strip() if isinstance(cell, str) else (str(cell) if cell is not None else "")
                             for cell in row]
                            for row in table
                        ]
                        cleaned = [row for row in cleaned if any(cell for cell in row)]
                        if cleaned:
                            all_tables.append({
                                "page": i,
                                "table_index": j + 1,
                                "rows": len(cleaned),
                                "columns": len(cleaned[0]) if cleaned else 0,
                                "data": cleaned,
                            })

        result["text"] = "\n\n".join(all_text)
        result["tables"] = all_tables
        if not result["pages"] and pdf.pages:
            result["pages"] = len(pdf.pages)

    except ImportError:
        log.warning("pdfplumber not installed")
        pdfplumber_failed = True
    except Exception as exc:
        log.warning("pdfplumber error: %s", exc)
        pdfplumber_failed = True

    # If both failed, the file is encrypted or corrupt
    if pypdf_failed and pdfplumber_failed:
        if is_encrypted:
            return {"filename": filepath.name, "type": "pdf",
                    "error": f"PDF is password-protected. Enter a password for '{filepath.name}'."}
        return {"filename": filepath.name, "type": "pdf",
                "error": f"Cannot read '{filepath.name}'. File may be corrupted."}

    return result


# ── XLSX ─────────────────────────────────────────────────────────────────────

def parse_xlsx(filepath: Path) -> dict[str, Any]:
    """Extract all sheets from an XLSX file as JSON (data only, no formulas).

    Returns:
        {
            "filename": str,
            "type": "xlsx",
            "sheets": {
                "Sheet1": {
                    "rows": int,
                    "columns": int,
                    "headers": list[str],    # first row
                    "data": list[list],      # all rows including header
                },
                ...
            }
        }
    """
    result: dict[str, Any] = {
        "filename": filepath.name,
        "type": "xlsx",
        "sheets": {},
    }

    try:
        import openpyxl

        wb = openpyxl.load_workbook(str(filepath), data_only=True, read_only=True)
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows_data: list[list] = []

            for row in ws.iter_rows(values_only=True):
                if row:
                    # Convert all values to strings for consistency
                    cleaned = [
                        str(cell).strip() if cell is not None else ""
                        for cell in row
                    ]
                    # Skip completely empty rows
                    if any(cell for cell in cleaned):
                        rows_data.append(cleaned)

            if rows_data:
                result["sheets"][sheet_name] = {
                    "rows": len(rows_data),
                    "columns": len(rows_data[0]) if rows_data else 0,
                    "headers": rows_data[0] if rows_data else [],
                    "data": rows_data,
                }

        wb.close()

    except ImportError:
        log.warning("openpyxl not installed")
        return {"error": "openpyxl not installed — install with: pip install openpyxl"}
    except Exception as exc:
        log.error("XLSX parsing failed: %s", exc)
        return {"error": f"Failed to parse {filepath.name}: {exc}"}

    return result


# ── CSV / TSV ────────────────────────────────────────────────────────────────

def parse_csv(filepath: Path) -> dict[str, Any]:
    """Parse CSV/TSV as a single-sheet table."""
    import csv

    rows_data: list[list] = []
    delimiter = "\t" if filepath.suffix.lower() == ".tsv" else ","

    try:
        with open(filepath, "r", encoding="utf-8-sig") as f:
            reader = csv.reader(f, delimiter=delimiter)
            for row in reader:
                cleaned = [cell.strip() for cell in row]
                if any(cell for cell in cleaned):
                    rows_data.append(cleaned)
    except Exception as exc:
        return {"error": f"Failed to read {filepath.name}: {exc}"}

    return {
        "filename": filepath.name,
        "type": "csv",
        "sheets": {
            "Sheet1": {
                "rows": len(rows_data),
                "columns": len(rows_data[0]) if rows_data else 0,
                "headers": rows_data[0] if rows_data else [],
                "data": rows_data,
            }
        },
    }


# ── Unified entry point ─────────────────────────────────────────────────────

SUPPORTED_EXTENSIONS = {
    ".pdf": "pdf",
    ".xlsx": "xlsx",
    ".xls": "xlsx",
    ".csv": "csv",
    ".tsv": "csv",
}


def parse_document(filepath: Path, password: str | None = None) -> dict[str, Any]:
    """Parse any supported document into a JSON-serializable dict.

    Args:
        filepath: Path to the document file.
        password: Optional password for encrypted PDFs.

    Returns:
        Dict with filename, type, and extracted content. May contain an
        "error" key if parsing failed.
    """
    ext = filepath.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        return {"error": f"Unsupported file type: {ext}. Supported: {list(SUPPORTED_EXTENSIONS)}"}

    doc_type = SUPPORTED_EXTENSIONS[ext]

    if doc_type == "pdf":
        return parse_pdf(filepath, password=password)
    elif doc_type == "xlsx":
        return parse_xlsx(filepath)
    elif doc_type == "csv":
        return parse_csv(filepath)

    return {"error": f"No parser available for {ext}"}


def parse_document_to_json_string(filepath: Path, password: str | None = None) -> str:
    """Parse document and return compact JSON string for agent consumption."""
    result = parse_document(filepath, password=password)
    return json.dumps(result, ensure_ascii=False, default=str)
