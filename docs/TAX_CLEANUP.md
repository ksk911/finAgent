# Tax Module Cleanup Plan

## Status: TODO

## 1. Kill `tax_tools.py` — consolidate to `tax_server.py` (:8766)

**Current state:**
- `tax_tools.py` (1681 lines, 9 tools) registers on main server (:8765) via `from finagent.mcp_server.server import mcp`
- `tax_server.py` (230 lines, 7 tools) runs standalone on :8766
- `arth-tax` agent → :8766. `arth`/`arth-test` agents → :8765
- Both call `service.py` underneath — duplicate tool surfaces

**What `tax_tools.py` has that `tax_server.py` doesn't:**
- `tax_parse_document` — parses uploaded PDFs via ConnectorRegistry
- `tax_check_deductions` — deduction gap analysis
- `_apply_manual_input()` (500+ lines) — inline field setter for `tax_update_filing`
- `_build_regime_comparison()`, `_format_issues()`, `_estimate_marginal_rate()` — response formatters

**What `tax_server.py` has that's better:**
- Uses `service.py` for everything (single code path)
- Uses Pydantic contracts (`FieldUpdate`, `SectionConfirmInput`) for input validation
- `tax_update_field` calls `service.update_field()` instead of inline mutation

**Migration:**
- [ ] Move `tax_parse_document` to `tax_server.py` (use `service.py` or create `service.parse_document()`)
- [ ] Move `tax_check_deductions` to `tax_server.py` (create `service.check_deductions()`)
- [ ] `tax_update_filing` on :8765 does inline field-setting with `_apply_manual_input()`. `tax_server.py` already has `tax_update_field` (per-field via contracts). Decide: keep per-field (cleaner) or port the bulk `tax_update_filing` (agent prefers it). Likely: port it to service, expose on :8766
- [ ] Delete `tax_tools.py`
- [ ] Remove `from finagent.mcp_server.tools import tax_tools` from `server.py:31`
- [ ] Point `arth`/`arth-test` agents at :8766 for tax tools (or add tax_server to their mcpServers)

**Risk:** `arth`/`arth-test` agents currently get tax tools from :8765 alongside other tools (portfolio, goals, etc). After removing tax_tools.py from :8765, these agents need `arth-tax-tools` added to their `agent.json` mcpServers config.

## 2. Remove `{agent_summary, ui_data, ui_component}` envelope from MCP tools

**Current state:**
- Every tax MCP tool returns `{"agent_summary": "...", "ui_data": {...}, "ui_component": "tax_*"}`
- `chat.py` intercepts `tool_call_update` events, extracts `ui_component`+`ui_data`, emits `[ACTION:tax_*] {...}` SSE
- `chat.js:452` calls `renderActionComponent(type, data, container)` on `[ACTION:*]` events
- `app.html:1911` — `renderActionComponent` only has renderers for `goal_card`, `comparison_table`, `profile_card`. Tax actions fall through to a generic JSON `<pre>` dump — **the tax UI components aren't even rendered**

**What to do:**
- [ ] Make MCP tools return plain data dicts (what the agent needs to compose its response)
- [ ] Remove `agent_summary`, `ui_data`, `ui_component` keys
- [ ] UI updates via REST polling: tax.html already calls `/tax/summary/{ay}` to refresh — trigger a refetch after agent response completes (on `[DONE]` SSE event)
- [ ] Clean up `chat.py:_translate_acp_event` — remove the `ui_component` extraction path for tax

**Files touched:**
- `tax_server.py` — every tool return
- `tax_tools.py` — every tool return (but this file is being deleted in #1)
- `chat.py` — `_translate_acp_event` (the `tool_call_update` handler)
- `chat.js` — `renderActionComponent` (no tax-specific change needed, tax never had custom renderers)

## 3. Merge `schema.py` into `contracts.py`

**Current state:**
- `contracts.py` — Pydantic input validators (`FieldUpdate`, `SectionConfirmInput`) + output shapes (`TaxSchema`, `SectionSchema`, `FieldSchema`)
- `schema.py` — 2 functions (`describe_schema`, `describe_section`) that use contracts.py output types
- `schema.py` imported by: `tax_server.py:18`, `tax_tools.py:1048` (2 callers)

**What to do:**
- [ ] Move `describe_schema()` and `describe_section()` into `contracts.py`
- [ ] Delete `schema.py`
- [ ] Update 2 import sites: `tax_server.py`, `tax_tools.py` (if not already deleted)
- [ ] Move `_EDIT_GUIDE` and `_LAYERS` dicts into `contracts.py`

**Note:** `models/tax.py` stays separate — it's the domain model imported by 26 files across all layers. Merging it into contracts would create circular deps.

## 4. Move `_apply_manual_input()` to `service.py`

**Current state:**
- `_apply_manual_input()` is 500+ lines in `tax_tools.py` — inline field setter
- `service.py` has `update_field()` (per-field, uses contracts validation)
- `api/tax.py` has its own inline field-setting in various endpoints

**What to do:**
- [ ] Create `service.update_filing(user_id, ay, input_type, values)` wrapping the bulk setter
- [ ] Or: keep only per-field `service.update_field()` and make the agent use it (cleaner but more tool calls)
- [ ] Decide approach, then delete the inline code from MCP/API layers

## 5. Agent-in-the-loop assembly — stop auto-writing to TaxFiling on upload

This is the biggest design change. Currently documents bypass the agent entirely.

### Current flow (broken)

```
Upload Form 16 → parse → save extraction_json (SOURCE) 
                       → ALSO auto-write salary/deductions onto TaxFiling (WORKING)
                       → agent never sees raw data before it lands on filing
```

Auto-assembly happens in 3 places:
- `api/tax.py:101` — `_apply_form16_to_filing()` at upload time: calls `apply_form16()` + `assemble()`, writes salary+deductions directly
- `api/tax.py:105` — `_apply_ais_to_filing()` — already a no-op (correct)
- `service.py:181` — `assemble(documents, base=filing)` runs again at compute time, re-merging all docs
- `tax_tools.py:318-323` — MCP `tax_parse_document` tool does same: `apply_form16()` + `assemble()` after parsing

**Problems:**
1. Agent never reviews raw extractions before they hit the filing
2. Salary/TDS marked as non-editable by agent (`schema.py:47-50`, `tool: None`) — if parser gets a number wrong, agent can't fix it
3. Capital gains, interest from "other" docs (broker P&L, bank statements uploaded as generic PDFs) — parser dumps raw text/tables but nobody places numbers on the filing. Compute runs with zeros.
4. No completeness check — AIS may show income (cap gains, interest, dividends) that has no corresponding data on the filing. The reconciler (`reconcile/__init__.py`) only checks internal consistency of what's IN the filing, never cross-references SOURCE vs WORKING.

### Desired flow

```
Upload doc → parse → save extraction_json (SOURCE) → STOP
                                                       ↓
Agent reads SOURCE via tax_get_source_data ←───────────┘
Agent reviews with user: "Your Form 16 shows gross salary ₹18L, TDS ₹1.8L. Correct?"
Agent writes to TaxFiling via tax_update_field (ALL sections now editable)
Agent confirms section via tax_confirm_section
```

Two clean objects:
- **SOURCE** (`tax_documents.extraction_json`) — immutable raw extraction, one per uploaded doc. Agent reads, never writes.
- **WORKING** (`tax_filings` TaxFiling) — fully editable by agent via MCP tools. Every section, including salary and TDS.

The agent IS the assembler. No auto-assembly.

### Changes required

**A. Make salary + TDS editable by agent**

`schema.py:47-50` (or `contracts.py` after merge):
```python
# BEFORE
"salary": {"tool": None, "note": "from Form 16 / API manual-input; chat edit lands in P6"},
"tds":    {"tool": None, "note": "from AIS / 26AS; chat edit lands in P6"},

# AFTER
"salary": {"tool": "tax_update_field", "input_type": "salary"},
"tds":    {"tool": "tax_update_field", "input_type": "tds"},
```

`service.update_field()` already handles salary and tds mechanically — `SECTION_FIELD_MAP` has both sections with all their fields, and `update_field` at `service.py:303-309` uses `setattr` via `model_path`. **No service code change needed** — just the schema/edit-guide declaring them editable.

For `tax_update_field` on `tax_server.py` — already works for any section in `SECTION_FIELD_MAP`. Salary and TDS fields are already there (`models/tax.py:865-938`). The only blocker was the `_EDIT_GUIDE` saying `tool: None`.

**B. Remove auto-assembly at upload time**

`api/tax.py` upload handler — remove these two calls:
```python
# Line 100-101: DELETE
if doc_type == "form16" and parsed_objects:
    _apply_form16_to_filing(user_id, assessment_year, parsed_objects)

# Line 103-105: KEEP (already a no-op)
if doc_type == "ais" and parsed_objects:
    _apply_ais_to_filing(user_id, assessment_year, parsed_objects)
```

Upload now only: parse → `save_tax_document()` → return extraction summary to UI. Filing stays untouched.

Also delete `_apply_form16_to_filing()` helper at `api/tax.py:1049-1084`.

**C. Remove auto-assembly at compute time**

`service.py:179-185` — remove:
```python
# DELETE this block from compute_filing():
try:
    from finagent.tax.io import assemble
    filing = assemble(user_id, parsed_documents=documents, base=filing)
except ...
```

Compute now operates on whatever's already in the TaxFiling. If agent hasn't placed numbers, they're zero. This is correct — compute should work on confirmed data, not silently re-assemble.

Keep `_apply_ais_prepaid()` at `service.py:187` for now — it's a narrow case (advance tax from AIS) that can move to agent later.

**D. Remove auto-assembly from MCP tax_parse_document**

`tax_tools.py:316-324` — remove the `apply_form16()` + `assemble()` block inside `tax_parse_document`. After parse, just save the document and return the extraction summary. Agent reads it via `tax_get_source_data` and decides where to place.

(This block dies anyway when `tax_tools.py` is deleted in #1.)

**E. Agent-side: update steering/skill to drive the new flow**

The `arth-tax` agent's steering docs need to say:
1. After user uploads, call `tax_get_source_data` to read raw extractions
2. Walk through each source doc with user, confirm numbers
3. Place numbers on filing via `tax_update_field` (section, field, value)
4. Confirm each section via `tax_confirm_section`
5. Then compute

**F. AIS cross-reference (completeness check)**

New reconciler check: compare AIS SOURCE data against WORKING filing to find **missing income**.

```
AIS says: equity LTCG ₹1.2L, FD interest ₹38K, dividend ₹8.2K
Filing has: equity LTCG ₹0, FD interest ₹0, dividend ₹0
→ Issue(type="missing_income", severity=WARNING,
        message="AIS reports FD interest ₹38K but filing has ₹0")
```

This goes in `reconcile/__init__.py`. Needs AIS data passed in — change `reconcile(filing)` signature to `reconcile(filing, source_data=None)` where `source_data` is the `SourceData` from `service.get_source_data()`. Or do it in `service.compute_filing()` which already has `documents`.

### What stays the same

- `service.update_field()` — already works for all sections including salary/tds
- `tax_update_field` MCP tool on :8766 — already works, validated by `FieldUpdate` contract
- `SECTION_FIELD_MAP` in `models/tax.py` — salary and tds fields already fully listed
- `get_non_zero_sections()` — still correct (only requires confirmation for non-zero sections)
- Export gate — still blocks on unconfirmed sections
- Connectors / parsers — still produce extraction_json, just don't auto-apply it

### Risk

- Users who don't chat with agent get an empty filing if they click Compute. Need UI handling: if filing has no non-zero sections after upload, prompt user to "Review with Arth" or show a manual input form.
- Existing filings with auto-assembled data — no migration needed. Already-populated fields stay. Only new uploads stop auto-assembling.

## 6. Delete `io/` assembler package

After #5, `assemble()` and `apply_form16()` are unused. The agent replaces the assembler.

- [ ] Delete `src/finagent/tax/io/__init__.py`
- [ ] Delete `src/finagent/tax/assembler.py` (shim was already deprecated)
- [ ] Remove `from finagent.tax.io import assemble` from `service.py`, `api/tax.py`, `tax_tools.py`

Keep `DOC_TYPE_TO_SECTIONS` mapping if needed elsewhere (move to `models/tax.py` or `contracts.py`).

## 7. "Verify" button — agent-driven document review

### Problem

User uploads 5 docs (Form 16, AIS, broker P&L, bank cert, MF statement). Today they either:
- Chat with agent manually and hope it reads everything, or
- Click Compute and get wrong/incomplete numbers because auto-assembly missed things

No single action that says: "I've uploaded everything, now review it all and get my filing right."

### What the button does

A "Verify with Arth" button on the Tax tab. One click triggers the agent to:

1. Call `tax_get_source_data` — read all uploaded raw extractions
2. Walk each source doc, extract numbers, place them on TaxFiling via `tax_update_field`
3. Cross-reference sources — Form 16 salary vs AIS salary, AIS interest vs bank cert interest
4. Ask user where numbers conflict: "Form 16 says FD interest ₹38K, AIS says ₹42K — which is correct?"
5. Handle "other" docs — read raw text/tables from broker P&Ls, bank statements, find income items
6. Confirm each section via `tax_confirm_section` as it finishes reviewing
7. Report what's done and what's still missing

User dumps files → hits Verify → agent does the work conversationally → TaxFiling is populated and verified → Compute runs on clean data.

### Implementation

**UI (tax.html):**
- Add "Verify" button next to Compute (disabled until at least one doc is uploaded)
- On click: send a pre-built prompt to `POST /chat/stream` with `agent=arth-tax`:
  ```
  "Review all my uploaded tax documents for AY 2026-27. Read the source data,
   place numbers on my filing, cross-check sources against each other, ask me
   about any conflicts, and confirm each section when done."
  ```
- Opens/focuses the chat sidebar so user can see agent working and answer questions
- Button shows progress: "Verifying salary..." → "Verifying interest..." based on `[ACTION:tax_section_confirmed]` events

**Agent steering (arth-tax steering docs):**

Add a verification workflow instruction:
```
When user triggers a full verification:
1. Call tax_get_source_data to see what's uploaded
2. Call tax_get_schema to see current filing state
3. For each source doc:
   a. Read the extracted data
   b. Place values on filing via tax_update_field for each field
   c. If values conflict between sources, present both to user and ask
   d. Confirm section via tax_confirm_section with proper judgements
4. After all docs processed:
   a. Check for missing income — AIS entries with no corresponding filing data
   b. Report: "X sections verified, Y sections need your input, Z items missing"
5. Never auto-confirm without showing the user the numbers first
```

**No new MCP tools needed.** The agent uses existing tools:
- `tax_get_source_data` — read raw docs
- `tax_get_schema` — see current filing state + what's confirmed
- `tax_update_field` — place numbers (now works for ALL sections including salary/TDS after #5A)
- `tax_confirm_section` — verify each section with judgements

**No new API endpoints needed.** The button just sends a chat message. The agent does everything via existing MCP tools.

### Edge cases

- **User uploads more docs after Verify** — unconfirms affected sections (already happens via `unconfirm_section`). User hits Verify again for the new docs.
- **Agent times out mid-verify** — sections it already confirmed stay confirmed. User can hit Verify again to continue, or use `quick_confirm_section` on remaining sections.
- **No docs uploaded** — button disabled. If clicked with zero docs, agent says "upload your docs first."
- **Partial docs** — agent reports what it could verify and what's still missing: "No capital gains doc found. Do you have MF/stock capital gains this year?"

---

## Execution Order

1. **#5A** — make salary+TDS editable (one-line change in `_EDIT_GUIDE`, zero risk)
2. **#2** — remove envelope from MCP tools
3. **#3** — merge schema into contracts
4. **#5B-D** — remove auto-assembly (upload, compute, MCP)
5. **#7** — add Verify button + agent steering for doc review workflow
6. **#5F** — AIS cross-reference in reconciler
7. **#4** — move `_apply_manual_input` to service
8. **#1** — kill `tax_tools.py`
9. **#6** — delete `io/` assembler

## 8. Flatten tax package — kill shims and wrapper packages

### Current mess

```
tax/
├── assembler.py          (shim → io/)
├── reconciler.py         (shim → reconcile/)
├── regime_optimizer.py   (shim → optimize/)
├── compute_engine/
│   ├── __init__.py       (29 lines, re-exports engine/ + gate)
│   └── gate.py           (69 lines, confirmed-data check)
├── engine/
│   ├── __init__.py       (5 lines, re-exports calculator)
│   ├── calculator.py     (109 lines, dispatches old/new)
│   ├── old_regime.py     (436 lines, actual math)
│   ├── new_regime.py     (374 lines, actual math)
│   ├── common.py         (170 lines, shared helpers)
│   ├── itr1_builder.py   (501 lines — serialization, NOT computation)
│   └── itr2_builder.py   (996 lines — serialization, NOT computation)
├── output/
│   └── __init__.py       (14 lines, re-exports builders FROM engine/)
├── optimize/
│   └── __init__.py       (83 lines, calls engine twice)
└── reconcile/
    └── __init__.py       (105 lines, advisory checks)
```

5 files are pure import-forwarding (3 shims + compute_engine/__init__ + output/__init__).
`engine/` mixes two concerns: tax math (calculator, old/new regime, common) and ITR serialization (itr1/itr2 builders).
`compute_engine/` exists only to add `gate.py` on top of `engine/`.

### Target structure

```
tax/
├── service.py            (unchanged — single backend surface)
├── contracts.py          (merged: contracts + schema + edit guide)
├── reconcile.py          (was reconcile/__init__.py — single file, 105 lines)
├── optimize.py           (was optimize/__init__.py — single file, 83 lines)
├── gate.py               (was compute_engine/gate.py — single file, 69 lines)
├── engine/
│   ├── __init__.py       (exports compute_tax, load_slabs)
│   ├── calculator.py     (dispatch)
│   ├── old_regime.py     (math)
│   ├── new_regime.py     (math)
│   └── common.py         (shared helpers)
├── builders/
│   ├── __init__.py       (exports build_itr1_json, build_itr2_json)
│   ├── itr1.py           (was engine/itr1_builder.py)
│   └── itr2.py           (was engine/itr2_builder.py)
├── validate/
│   ├── __init__.py
│   ├── validator.py
│   ├── cbdt_rules_itr1.py
│   ├── cbdt_rules_itr2.py
│   └── result.py
└── data/
    └── *.json            (slab configs, schemas)
```

Changes:
- **3 shims deleted** — `assembler.py`, `reconciler.py`, `regime_optimizer.py`
- **reconcile/, optimize/ flattened** — single-file packages become single files
- **gate.py promoted** — `compute_engine/gate.py` → `tax/gate.py`. Delete `compute_engine/` package.
- **builders separated from engine** — `itr1_builder.py`, `itr2_builder.py` move to `tax/builders/`. Engine is pure math. Builders are pure serialization. Different concerns, different package.
- **output/ deleted** — was just a re-export wrapper for builders

### Import updates

| Old import | New import | Files to update |
|-----------|-----------|----------------|
| `from finagent.tax.reconciler import ...` | `from finagent.tax.reconcile import ...` | 0 prod (1 test) |
| `from finagent.tax.regime_optimizer import ...` | `from finagent.tax.optimize import ...` | `api/tax.py:28`, 2 tests |
| `from finagent.tax.compute_engine.gate import ...` | `from finagent.tax.gate import ...` | `service.py`, `optimize.py`, 4 tests |
| `from finagent.tax.compute_engine import ...` | `from finagent.tax.engine import ...` or `from finagent.tax.gate import ...` | 4 tests |
| `from finagent.tax.output import ...` | `from finagent.tax.builders import ...` | `service.py:217` |
| `from finagent.tax.engine.itr1_builder import ...` | `from finagent.tax.builders.itr1 import ...` | 1 test |
| `from finagent.tax.engine.itr2_builder import ...` | `from finagent.tax.builders.itr2 import ...` | 1 test |

### Also: `api/tax.py` cleanup (1100 lines)

`api/tax.py` has ~400 lines of inline helpers that duplicate service logic:
- `_apply_form16_to_filing()` (35 lines) — deleted in #5B
- `_apply_ais_to_filing()` (15 lines) — already a no-op, delete
- `_serialize()` (20 lines) — used everywhere, keep or move to models
- Various inline field-setting in endpoints — should call `service.update_field()`

After #5 (remove auto-assembly) and #4 (move manual input to service), `api/tax.py` should shrink to ~600 lines of thin endpoint handlers.

---

## Execution Order

1. **#5A** — make salary+TDS editable (one-line change in `_EDIT_GUIDE`)
2. **#2** — remove envelope from MCP tools
3. **#3** — merge schema into contracts
4. **#5B-D** — remove auto-assembly
5. **#7** — add Verify button + agent steering
6. **#5F** — AIS cross-reference in reconciler
7. **#4** — move `_apply_manual_input` to service
8. **#1** — kill `tax_tools.py`
9. **#6** — delete `io/` assembler
10. **#8** — flatten tax package (shims, wrappers, builders separation)

## 9. Agent can't edit personal info — export gate will always fail

**Problem:** The export gate (`service.py:226`) checks `get_unconfirmed_personal_sections()` which requires identity (PAN, name), address, and bank details confirmed. But:
- No MCP tool exists for personal info — agent can't set PAN, Aadhaar, address, bank
- ITR builders hardcode `"placeholder@example.com"` (`itr1_builder.py:107`, `itr2_builder.py:155`)
- REST has `POST /tax/personal-info/{ay}` but agent has no equivalent
- Verify flow (#7) will confirm all income sections, then `generate_itr` fails on personal info

**Fix:**
- [ ] Add `tax_update_personal_info` MCP tool on tax_server.py — takes PAN, name, DOB, email, address, bank fields
- [ ] Add `service.update_personal_info()` to validate and persist
- [ ] Add personal info section to `SECTION_FIELD_MAP` or handle separately (personal info has string fields, not just floats — `update_field` only takes `value: float`)
- [ ] Include personal info in the Verify flow (#7) — agent asks for PAN, address, bank after income verification
- [ ] Remove placeholder email from builders — use `filing.personal_info.email`

## 10. ITR-2 CBDT validation is a stub

**Problem:** `cbdt_rules_itr2.py` is entirely TODO. Returns one warning, zero errors. Any ITR-2 JSON passes our validation but the portal will reject it. Real users with capital gains, crypto, F&O, or multiple properties get ITR-2 — they'll download JSON, upload to portal, get rejected.

ITR-1 rules (`cbdt_rules_itr1.py`, 533 lines) are implemented. The gap is ITR-2 only.

**Key rules needed** (from the TODO comments in the file):
- Schedule CG arithmetic (STCG + LTCG totals per asset class)
- Schedule 112A per-ISIN consistency
- Schedule BP (F&O turnover vs profit, 44ADA presumptive)
- Schedule VDA (crypto flat 30%, no set-off)
- Schedule HP (multi-property NAV computation)
- Shared rules with ITR-1 should be extracted into common module

**Fix:**
- [ ] Get ITR-2 validation rules PDF from incometax.gov.in
- [ ] Implement Category A rules (hard reject) first
- [ ] Extract shared ITR-1/ITR-2 rules into `validate/common.py`

## Functional gaps (not cleanup — future features)

- **No loss carry-forward / set-off** — engine drops losses beyond current year's gain. Capital loss should carry forward 8 years. F&O business loss same. Needs multi-year filing linkage.
- **No multi-year awareness** — each AY is isolated. Can't carry forward losses, can't pre-populate returning filer data, can't check if user's regime choice is locked from prior year.
- **No TDS reconciliation against 26AS/AIS** — reconciler checks internal consistency but never cross-references TDS credits against what the government has on record. User could claim TDS credit the portal will reject.

---

## Files to Delete After Full Cleanup
- `src/finagent/mcp_server/tools/tax_tools.py`
- `src/finagent/tax/schema.py`
- `src/finagent/tax/io/` (entire package)
- `src/finagent/tax/assembler.py`
- `src/finagent/tax/reconciler.py`
- `src/finagent/tax/regime_optimizer.py`
- `src/finagent/tax/compute_engine/` (entire package — gate.py promoted to tax/)
- `src/finagent/tax/output/` (entire package — replaced by builders/)
