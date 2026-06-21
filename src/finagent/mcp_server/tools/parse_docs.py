"""MCP tools: parse_pdf, parse_xlsx — generic document extraction for the agent.

These tools expose the connector-level parsers so the agent can directly
extract text/tables from PDFs and sheet data from XLSX files at runtime.
"""

import logging
from pathlib import Path

from finagent.mcp_server.context import resolve_context_from_env, _make_error_response
from finagent.mcp_server.server import mcp
from finagent.connectors.generic_document import parse_pdf as _parse_pdf, parse_xlsx as _parse_xlsx

log = logging.getLogger("finagent.mcp_server.tools.parse_docs")


@mcp.tool(
    description=(
        "Parse a PDF file and extract text, tables, and metadata as JSON. "
        "Use this when you need to read financial documents, bank statements, "
        "CAS statements, Form 16, or any PDF the user has uploaded.\n\n"
        "PASSWORD: If the PDF is encrypted (password-protected), the user must "
        "provide the password. For CAS statements, this is usually the PAN number. "
        "For bank interest certificates, it's typically the PAN or account number.\n\n"
        "Returns: JSON with filename, type, pages, text (all extracted text), "
        "tables (list of tables with page, rows, columns, headers, data), and "
        "metadata (author, title, etc. if available).\n\n"
        "The filepath must be accessible — files uploaded via the tax page are "
        "stored in the uploads directory within the agent's readable paths."
    )
)
def parse_pdf(
    filepath: str,
    user_id: int | None = None,
    password: str | None = None,
) -> dict:
    """Parse a PDF file into structured JSON.

    Parameters:
    - filepath: Absolute or relative path to the PDF file.
    - user_id: The user's ID (from profile context).
    - password: Password for encrypted PDFs. Required for CAS/bank statements.
    """
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("parse_pdf auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    path = Path(filepath)
    if not path.exists():
        return _make_error_response("not_found", f"File not found: {filepath}")

    ctx.log.info("parse_pdf: %s", path.name)
    result = _parse_pdf(path, password=password)

    if result.get("error"):
        return _make_error_response("parse_error", result["error"])

    # Build agent_summary
    lines = [f"PDF: {result['filename']} ({result['pages']} pages)"]
    if result.get("metadata"):
        meta = result["metadata"]
        if meta.get("/Title"): lines.append(f"Title: {meta['/Title']}")
        if meta.get("/Author"): lines.append(f"Author: {meta['/Author']}")
    lines.append(f"Text: {len(result['text']):,} characters extracted")
    if result.get("tables"):
        lines.append(f"Tables: {len(result['tables'])} found")
        for t in result["tables"]:
            lines.append(f"  - Page {t['page']}: {t['rows']}r × {t['columns']}c")
    lines.append(f"\nFull text start: {result['text'][:500]}...")

    return {
        "agent_summary": "\n".join(lines),
        "data": result,
        "ui_component": "document_parsed_card",
    }


@mcp.tool(
    description=(
        "Parse an Excel (.xlsx, .xls) or CSV (.csv, .tsv) file and extract "
        "all sheets/tables as JSON. Uses data_only mode — formula values are "
        "read as cached numbers, formulas themselves are ignored.\n\n"
        "Use this when you need to read spreadsheets the user has uploaded — "
        "portfolio trackers, broker P&L statements, expense records, etc.\n\n"
        "Returns: JSON with filename, type, and a 'sheets' dict where each "
        "sheet has rows count, headers (first row), and data (all rows)."
    )
)
def parse_xlsx(
    filepath: str,
    user_id: int | None = None,
) -> dict:
    """Parse an Excel or CSV file into structured JSON.

    Parameters:
    - filepath: Absolute or relative path to the spreadsheet file.
    - user_id: The user's ID (from profile context).
    """
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("parse_xlsx auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    path = Path(filepath)
    if not path.exists():
        return _make_error_response("not_found", f"File not found: {filepath}")

    ctx.log.info("parse_xlsx: %s", path.name)
    result = _parse_xlsx(path)

    if result.get("error"):
        return _make_error_response("parse_error", result["error"])

    # Build agent_summary
    lines = [f"Spreadsheet: {result['filename']} ({len(result.get('sheets', {}))} sheets)"]
    for name, sheet in result.get("sheets", {}).items():
        lines.append(f"  Sheet '{name}': {sheet['rows']}r × {sheet['columns']}c")
        if sheet.get("headers"):
            lines.append(f"    Headers: {', '.join(sheet['headers'][:8])}")
            if len(sheet['headers']) > 8:
                lines[-1] += f" (+{len(sheet['headers']) - 8} more)"
    if len(str(result)) > 2000:
        lines.append(f"\n(Full data is {len(str(result)):,} chars — request specific sheets if needed)")

    return {
        "agent_summary": "\n".join(lines),
        "data": result,
        "ui_component": "document_parsed_card",
    }
