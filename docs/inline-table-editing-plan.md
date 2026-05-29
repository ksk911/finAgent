# Proposal: Inline Editing on Dashboard Tables

**Status:** Proposal  
**Author:** Arth team  
**Date:** 2026-05-27

---

## Problem

The dashboard has several data tables that are currently read-only:

- **Mutual Funds tab** — holdings table (scheme, invested, current value, XIRR)
- **Profile tab** — accordion sections with form inputs, but no inline editing on the summary view
- **Assets** — FDs, gold, loans, EPF/PPF shown as cards but not editable in place

Users who want to correct a value (wrong invested amount, wrong loan EMI) must either go to the Profile tab and find the right section, or describe the correction in chat. Neither is obvious.

---

## Proposal

Allow users to **click any editable cell in a dashboard table to edit it inline**. Changes are saved immediately on blur/Enter. No separate edit mode, no modal.

The agent is notified of the change via the context hash mechanism — on the next chat turn, a `<fyi>` block tells it what changed.

---

## Which tables get inline editing

| Table | Editable fields | Read-only fields |
|-------|----------------|-----------------|
| **MF Holdings** | `invested_value`, `units` (for manually-added holdings) | `scheme_name`, `current_value`, `xirr`, `nav` (computed/live) |
| **FD / Loan / Gold / EPF cards** | All user-declared fields (amount, rate, EMI, maturity) | None |
| **Profile sections** | Already have form inputs — add inline edit to the summary row view | — |
| **Goals table** | `target_amount`, `target_date` | `template`, `linked_folios` |

CAS-imported holdings (source = `cas_upload`) have `invested_value` and `units` editable — user may want to correct a parsing error. `current_value` and `xirr` are always computed from live NAV, never editable.

---

## UX

```
User hovers over "Invested" cell in holdings table
→ Cell gets a subtle underline / pencil icon appears
→ User clicks → cell becomes an input field, value selected
→ User types new value, presses Enter or clicks away
→ Spinner briefly, then cell shows new value
→ Toast: "Invested amount updated"
```

No confirmation step for small edits. For destructive changes (deleting a holding), a confirmation dialog.

---

## Architecture

```
User edits cell → blur/Enter fires
      ↓
PATCH /profile/assets/{asset_type}/{asset_id}  {field: value}
  or
PATCH /holdings/{folio}  {invested_value: 50000}
      ↓
DB updated → context hash invalidated
      ↓
Next chat turn: <fyi>Holdings updated: Parag Parikh invested_value=₹50,000</fyi>
```

---

## Files

### New files

None.

### Modified files

| File | Change |
|------|--------|
| `src/ui/pages/app.html` | Add `contenteditable` or `<input>` toggle on editable cells. Add `PATCH` call on blur/Enter. Add pencil icon on hover. |
| `src/finagent/api/holdings.py` | Add `PATCH /holdings/{folio}` endpoint for updating `invested_value` / `units` on a specific holding |
| `src/finagent/api/profile.py` | Add `PATCH /profile/assets/{asset_type}/{asset_id}` for updating individual asset fields |

### Files NOT touched

| File | Why |
|------|-----|
| `src/finagent/storage/` | `save_assets` and `reconcile_and_save` already handle partial updates |
| `src/finagent/kiro/` | Context hash mechanism already handles notifying the agent |
| `agent/` | No agent config change needed |

---

## API design

### PATCH /holdings/{folio}
```json
PATCH /holdings/DEMO-001%2FParag+Parikh+Flexi+Cap
{
  "invested_value": 50000,
  "units": 123.456
}
→ 200 {"ok": true}
```

### PATCH /profile/assets/{asset_type}/{asset_id}
```json
PATCH /profile/assets/fd/3
{
  "amount": 600000,
  "rate": 7.5
}
→ 200 {"ok": true}
```

Both endpoints call existing storage functions (`reconcile_and_save`, `save_assets`) — no new storage logic.

---

## Editable cell implementation (UI)

Two approaches:

**Option A — `contenteditable` span**
Simple. Cell renders as `<span contenteditable="true">₹50,000</span>`. On blur, parse value and PATCH.

**Option B — Click-to-input**
Cell renders as `<span onclick="makeEditable(this)">₹50,000</span>`. Click replaces span with `<input>`, focused. On blur/Enter, PATCH and replace back with span.

Option B is cleaner — avoids `contenteditable` quirks with formatted numbers (commas, ₹ symbol).

---

## Visual design

- Editable cells: subtle dashed underline on hover, pencil icon (12px) appears on right
- Active edit: cell becomes white input with blue border, no other UI changes
- Save: spinner in cell for 300ms, then updated value
- Error: cell reverts to original value, red flash, tooltip "Save failed"
- Read-only cells: no hover effect, no pencil icon

---

## Agent awareness

No change needed. The existing context hash mechanism handles it:

1. User edits a cell → PATCH saves to DB
2. Context hash changes
3. Next chat turn: `chat.py` detects hash change → prepends `<fyi>` with diff
4. Agent sees "Holdings updated: Parag Parikh invested_value=₹50,000" and can factor it into advice

---

## Risks and mitigations

| Risk | Mitigation |
|------|-----------|
| User accidentally edits a cell | Undo: show "Undo" in toast for 5s, PATCH back to original value |
| User edits live NAV / XIRR (computed fields) | Mark these cells as read-only — no hover effect, no pencil icon |
| Concurrent edit (user edits same field in chat and table) | Last write wins — both go through same storage layer |
| Mobile: hover doesn't work | Show pencil icon always on mobile (not just on hover) |

---

## Implementation order

1. `src/finagent/api/holdings.py` — `PATCH /holdings/{folio}`
2. `src/finagent/api/profile.py` — `PATCH /profile/assets/{asset_type}/{asset_id}`
3. `src/ui/pages/app.html` — editable cells on holdings table
4. `src/ui/pages/app.html` — editable cells on asset cards (FD, loan, gold)
5. Test: edit invested value → verify DB updated, XIRR recomputed, agent sees `<fyi>` next turn
6. Test: try to edit NAV/XIRR → verify read-only

---

## Out of scope

- Inline editing of scheme name (would break CAS reconciliation)
- Adding new holdings from the table (use chat or upload)
- Bulk edit / CSV import
- Edit history / audit log
