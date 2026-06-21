# Generic Document Parser — Plan

## Architecture: Two parsers, three surfaces

```
finagent/connectors/generic_document.py   ← core parsing logic (no I/O beyond filepath)
    ├── parse_pdf(filepath, password=None) → dict
    └── parse_xlsx(filepath) → dict

finagent/mcp_server/tools/parse_docs.py   ← MCP tools for agent
    ├── @mcp.tool  parse_pdf(filepath, password?, user_id) → {agent_summary, data}
    └── @mcp.tool  parse_xlsx(filepath, user_id) → {agent_summary, data}

finagent/api/tax.py                        ← HTTP endpoint for UI upload
    └── POST /tax/upload-other (files[], password?) → {results}
```

Two tools (not one with type argument) because:
- PDF takes optional password, XLSX does not
- Different output schemas (pages/tables vs sheets)
- Cleaner for agent tool selection — no guesswork

## Phase 1: Core parsers (`generic_document.py`)

### `parse_pdf(filepath, password=None) → dict`
```json
{
  "filename": "...", "type": "pdf",
  "pages": 5, "metadata": {...},
  "text": "--- Page 1 ---\n...",
  "tables": [{"page": 1, "index": 1, "rows": N, "headers": [...], "data": [[...]]}]
}
```
- Uses `pypdf` for metadata + page count + password decrypt
- Uses `pdfplumber` for text + table extraction
- Handles `ImportError` gracefully (returns error dict, not crash)

### `parse_xlsx(filepath) → dict`
```json
{
  "filename": "...", "type": "xlsx",
  "sheets": {"Sheet1": {"rows": N, "headers": [...], "data": [[...]]}}
}
```
- Uses `openpyxl(data_only=True, read_only=True)` — cached values, no formulas
- Reads all sheets, each as list-of-lists
- Skips empty rows
- Values cast to string (no type inference — agent gets raw text)

## Phase 2: MCP tool registration (`mcp_server/tools/parse_docs.py`)

Two tools registered on the shared FastMCP instance:
- `parse_pdf(filepath, password=None, user_id)` — calls `generic_document.parse_pdf()`, returns `{agent_summary, data, ui_component}`
- `parse_xlsx(filepath, user_id)` — calls `generic_document.parse_xlsx()`, returns `{agent_summary, data, ui_component}`

`agent_summary` gives the agent a readable text preview. `data` carries the full JSON for programmatic use.

Both imported in `server.py` alongside existing tool imports.

## Phase 3: Backend endpoint (`POST /tax/upload-other`)

Already done in `tax.py`. Receives files, saves to temp, calls `generic_document.parse_*`, stores via `save_tax_document()`.

## Phase 4: Frontend UI (`tax.html` + `tax.js`)

Already partially done (HTML card added). Need JS handler `uploadOtherDocs()`:
- Collects files from `#tax-file-input-other_docs`
- Reads password from `#tax-pdf-password-other_docs`
- POST to `/tax/upload-other` as FormData
- Shows progress bar
- Displays parsed results (filenames, pages, sheets count)

## Files Changed
| File | Change |
|------|--------|
| `finagent/connectors/generic_document.py` | Rewrite — `parse_pdf()`, `parse_xlsx()` as public API |
| `finagent/mcp_server/tools/parse_docs.py` | NEW — MCP tool wrappers |
| `finagent/mcp_server/server.py` | Import parse_docs |
| `finagent/api/tax.py` | Already done — `POST /tax/upload-other` |
| `src/ui/pages/tax.html` | Already done — `#card-other-docs` |
| `src/ui/static/js/tax.js` | Add `uploadOtherDocs()` + file listener |
