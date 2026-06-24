# Tax Experience Audit — Fix Plan

> Generated from a full end-to-end audit of the tax filing feature for a new user.
> Each item is independent and can be picked up one at a time.
> Priority: P0 = must fix now, P1 = fix this sprint, P2 = next sprint, P3 = backlog.

---

## 1. Add Validator Module

**Priority:** P0  
**Status:** Not started  
**Location:** `src/finagent/tax/engine/validator.py` (new file)

### Problem

The code references `finagent.tax.engine.validator.validate_filing` in both `api/tax.py` (ITR download gate) and `tax_tools.py` (ITR generation tool), but the module doesn't exist. Currently wrapped in try/except so it silently skips — only a basic "gross salary > 0" check runs.

### Key Asset: Official CBDT JSON Schemas

We have the official ITR JSON schemas from the income tax portal:
- `src/finagent/tax/data/itr1_schema_ay2026_27.json` — ITR-1 (draft-04, ~4,800 lines)
- `src/finagent/tax/data/itr2_schema_ay2026_27.json` — ITR-2 (draft-04, ~14,400 lines)

The `jsonschema` library (v4.26.0) is already installed in the project venv. We should validate our generated ITR JSON against these schemas before export.

### What to build

Two layers of validation:

#### Layer 1: Pre-computation validation (`validate_filing`)

`validate_filing(filing: TaxFiling) -> tuple[list[str], list[str]]` — checks the filing data BEFORE ITR JSON is generated.

**Errors (block ITR export):**
- PAN format valid (`[A-Z]{5}[0-9]{4}[A-Z]`)
- Aadhaar is 12 digits
- Name is not empty
- Address, city, PIN, state all present
- Bank details (name, account, IFSC) present
- At least one income source has data (gross salary > 0 or other income > 0)
- If ITR-1: total income ≤ ₹50L, no business/professional income, no crypto
- If ITR-2: all required schedules have data (CG transactions if LTCG claimed)
- TDS salary ≤ gross salary (sanity check)
- No negative income values (except house property loss)

**Warnings (allow export but flag):**
- Deductions claimed but under new regime (won't apply)
- 80C exceeds ₹1.5L limit (will be capped)
- Advance tax paid > total liability (possible over-payment)
- AIS TDS != Form 16 TDS (mismatch to verify)
- House property interest > ₹2L for self-occupied (will be capped)

#### Layer 2: Post-generation schema validation (`validate_itr_json`)

`validate_itr_json(itr_json: dict, itr_form: str) -> tuple[list[str], list[str]]` — validates the generated ITR JSON against the official CBDT schema.

```python
import json
from pathlib import Path
from jsonschema import Draft4Validator

def validate_itr_json(itr_json: dict, itr_form: str) -> tuple[list[str], list[str]]:
    """Validate generated ITR JSON against official CBDT schema.
    
    Args:
        itr_json: The generated ITR JSON dict
        itr_form: "ITR-1" or "ITR-2"
    
    Returns:
        (errors, warnings) — errors mean the JSON won't be accepted by the portal
    """
    data_dir = Path(__file__).resolve().parent.parent / "data"
    
    if itr_form == "ITR-1":
        schema_path = data_dir / "itr1_schema_ay2026_27.json"
    else:
        schema_path = data_dir / "itr2_schema_ay2026_27.json"
    
    with open(schema_path) as f:
        schema = json.load(f)
    
    validator = Draft4Validator(schema)
    errors = []
    warnings = []
    
    for error in sorted(validator.iter_errors(itr_json), key=lambda e: list(e.path)):
        path = " → ".join(str(p) for p in error.absolute_path)
        msg = f"{path}: {error.message}" if path else error.message
        
        # Classify: required field missing = error, type mismatch = error,
        # additionalProperties = warning (extra fields won't break portal)
        if error.validator == "additionalProperties":
            warnings.append(f"Extra field: {msg}")
        else:
            errors.append(msg)
    
    return errors, warnings
```

### Integration into the ITR export flow

```
Filing data → validate_filing() → [pass] → build ITR JSON → validate_itr_json() → [pass] → export
                                   ↓ fail                                          ↓ fail
                              return errors                                    return schema errors
```

In `api/tax.py` `/tax/itr-json/{ay}` endpoint:
1. Run `validate_filing(filing)` — gate on errors
2. Build ITR JSON via `build_itr1_json()` or `build_itr2_json()`
3. Run `validate_itr_json(itr_json, itr_form)` — gate on errors
4. Only if both pass: persist and return the JSON

### Files to create/modify

- Create: `src/finagent/tax/engine/validator.py` (both `validate_filing` and `validate_itr_json`)
- Create: `src/tests/tax/test_validator.py`
- Schemas already placed: `src/finagent/tax/data/itr1_schema_ay2026_27.json`, `itr2_schema_ay2026_27.json`
- Modify: `src/finagent/api/tax.py` — add schema validation step after ITR JSON generation
- Modify: `src/finagent/mcp_server/tools/tax_tools.py` — same in `tax_generate_itr`
- Modify: Remove try/except wrappers once module exists

### Once done

The filing status flow becomes: `computed → validated → exported` (currently skips validated). Set status to `validated` after passing both validation layers, before returning the ITR JSON to the user.

---

## 2. Assembler — Not Required

**Priority:** N/A  
**Decision:** Skip

The assembler stub (`tax/assembler.py`) is intentionally not being built. Arth handles document reconciliation conversationally during chat — the agent calls `tax_get_source_data`, compares Form 16 vs AIS, asks the user about discrepancies, and updates via `tax_update_filing`.

The direct `_apply_form16_to_filing` and `_apply_ais_to_filing` functions in `api/tax.py` handle the initial auto-population from document upload. This is sufficient.

**Action:** Add a comment in `tax/assembler.py` documenting this decision so future devs don't try to implement it.

---

## 3. Fix ITR-1 Builder Personal Info

**Priority:** P0  
**Status:** Not started  
**Location:** `src/finagent/tax/engine/itr1_builder.py`

### Problem

`_build_personal_info()` in `itr1_builder.py` uses hardcoded placeholders:
```python
"PAN": "AAAAA0000A",
"DOB": "1990-01-01",
"MobileNo": 9999999999,
"EmailAddress": "placeholder@example.com",
```

Meanwhile, ITR-2 builder correctly uses `filing.personal_info` fields. This means any ITR-1 user who downloads the JSON gets dummy data that won't pass portal validation.

### Fix

Replicate the ITR-2 approach in `_build_personal_info()`:
- Use `filing.personal_info.pan` (or fallback to placeholder only if empty)
- Split `filing.personal_info.name` into FirstName/SurName
- Use actual DOB, mobile, email, address from personal_info
- Use `_state_code(filing.personal_info.state)` for StateCode

### Files to modify

- `src/finagent/tax/engine/itr1_builder.py` — `_build_personal_info()` function
- Add test in `src/tests/tax/` that verifies personal info flows into ITR-1 JSON

---

## 4. AIS Password Middle Segment Management

**Priority:** P1  
**Status:** Not started  
**Location:** `src/finagent/connectors/ais.py`, `src/ui/static/js/tax.js`

### Problem

The AIS decryption password is constructed as `{pan_lowercase}{middle_segment}{dob_ddmmyyyy}`. The middle segment `GQ39%*g` is hardcoded in both:
- Python: `ais.py` line 30 (`_PASSWORD_MIDDLE = "GQ39%*g"`)
- JavaScript: `tax.js` in `uploadTaxDoc('ais')` (`fd.append('password', pan + 'GQ39%*g' + dob)`)

The IT department updates this across AIS Utility versions. When they do, all decryption fails.

### Research needed

Check the income tax portal's AIS Utility documentation for:
- Is the middle segment version-specific? Does it change per AIS file version?
- Is there a header/marker in the encrypted file that indicates which segment to use?
- What historical middle segments have been used?

### Solution approach

1. **Try multiple candidates** — maintain a list of known middle segments in a config file (`src/finagent/tax/data/ais_passwords.json`), try each one until decryption succeeds.

2. **Emit metrics on failure** — when all candidates fail, log a structured metric:
   ```python
   log.warning("ais_decrypt_all_candidates_failed", extra={
       "file_size": len(content),
       "first_64_chars": content[:64],  # IV+salt (safe to log)
       "candidates_tried": len(candidates),
   })
   ```

3. **Surface clear user error** — if decryption fails after trying all segments:
   - "AIS decryption failed. This may be a newer AIS format. Please verify your PAN and DOB are correct, or try downloading a fresh AIS from the portal."

4. **Add monitoring** — track success/failure rate of AIS decryption to detect when the IT department changes the segment.

### Files to modify

- `src/finagent/connectors/ais.py` — update `_build_password_candidates()` to use the config
- Create: `src/finagent/tax/data/ais_passwords.json` — list of known middle segments
- `src/ui/static/js/tax.js` — keep JS in sync (or move password construction server-side entirely)
- Add logging/metrics for decrypt success/failure

---

## 5. Make "Verify with Arth" Intuitive

**Priority:** P1  
**Status:** Not started  
**Location:** `src/ui/pages/tax.html`, `src/ui/static/js/tax.js`

### Problem

The "✓ Verify with Arth" button on each income card is a mandatory step before ITR download, but:
- No explanation of what it does or why it's needed
- Clicking it opens the chat panel with a pre-written message — new users don't understand the chat-as-verification model
- There's no visual connection between the button and the chat sidebar

### Solutions

1. **Add tooltip/context text below each verify button:**
   ```
   "Arth will cross-check these numbers against your documents and flag any issues."
   ```

2. **Add a brief explainer banner at the top of the Income tab** (first time only):
   ```
   "💡 Each section needs to be verified by Arth before you can download your ITR.
    Click 'Verify with Arth' and I'll review the numbers against your Form 16 and AIS."
   ```

3. **Visual cue when chat opens** — pulse/highlight the chat panel border when verification starts. Add a "Verifying..." state on the button that clearly shows Arth is working.

4. **Auto-open chat panel** when "Verify with Arth" is clicked (if it's collapsed).

5. **After verification completes** (section confirmed via WebSocket event), update the button to "✅ Verified" with green styling and show a brief toast confirming the outcome.

### Files to modify

- `src/ui/pages/tax.html` — add explainer banner, tooltip text
- `src/ui/static/js/tax.js` — auto-open chat, handle `tax_section_confirmed` event to update UI
- `src/ui/static/css/tax.css` — pulse animation for chat panel during verification

---

## 6. Guide User on Flow Order

**Priority:** P1  
**Status:** Not started  
**Location:** `src/ui/pages/tax.html`, `src/ui/static/js/tax.js`

### Problem

A new user lands on the Tax page and sees 5 tabs but has no understanding of the progression: upload → review → verify → compute → download. The flow is implicit.

### Solutions

1. **Step indicator above the tabs** — a minimal progress bar:
   ```
   ① Upload Docs → ② Personal Info → ③ Review Income → ④ Verify & Compute → ⑤ Download
   ```
   With completed steps greyed/checked, current step highlighted.

2. **Welcome state for new users** — when no documents are uploaded, show a friendly "Get Started" card on the Documents tab:
   ```
   "Ready to file your taxes? Here's how it works:
    1. Upload Form 16 + AIS (2 min)
    2. Review your income data — we'll pre-fill from documents
    3. Ask Arth to verify each section
    4. Compute tax & download ITR JSON
    5. Upload to incometax.gov.in — done!
    
    Let's start with your Form 16 →"
   ```

3. **Contextual "next step" prompts** — after each major action (upload complete, personal info confirmed, all sections verified), show a brief nudge about what to do next.

### Files to modify

- `src/ui/pages/tax.html` — add step indicator, welcome state
- `src/ui/static/js/tax.js` — logic to track progress, show/hide welcome state
- `src/ui/static/css/tax.css` — step indicator styling

---

## 7. Filing Status: Add "validated" State

**Priority:** P1 (dependent on #1)  
**Status:** Blocked by validator module

### Problem

Status flow is documented as `draft → documents_parsed → computed → validated → exported` but code jumps directly from `computed` to `exported`. The `validated` state is never set.

### Fix

Once the validator module exists (#1):
1. After `compare_regimes()` succeeds in `/tax/compute`, set status to `computed`
2. When `/tax/itr-json` is called, run `validate_filing()` first
3. If validation passes, set status to `validated` before building ITR JSON
4. After ITR JSON is built, set status to `exported`

This gives users and the UI a clear signal: "your filing has been validated and is ready for export."

### Files to modify

- `src/finagent/api/tax.py` — `/tax/itr-json` endpoint
- `src/finagent/mcp_server/tools/tax_tools.py` — `tax_generate_itr` tool

---

## 8. Navigate to Exact Section from Validation Errors

**Priority:** P2 (good to have)  
**Status:** Not started  
**Location:** `src/ui/static/js/tax.js`

### Problem

When validation errors appear in the Summary tab, there's no way to jump directly to the section that needs fixing. User has to manually navigate back through tabs.

### Solution

Add a "Fix →" link next to each validation error that:
1. Maps the error to a specific tab and card (e.g., "PAN missing" → Personal Info → Identity card)
2. Calls `switchTaxTab('personal')` and then `toggleCard('identity')`
3. Scrolls to and highlights the relevant field

### Implementation

Create a mapping from validation error patterns to tab+card:
```javascript
const ERROR_LOCATIONS = {
  'PAN': { tab: 'personal', card: 'identity', field: 'pi-pan' },
  'Aadhaar': { tab: 'personal', card: 'identity', field: 'pi-aadhaar' },
  'address': { tab: 'personal', card: 'address', field: 'pi-address' },
  'bank': { tab: 'personal', card: 'bank', field: 'pi-bank-name' },
  'salary': { tab: 'income', card: 'salary' },
  // ... etc
};
```

---

## 9. saveAllInputs Writes Only Source-Populated Data

**Priority:** P2  
**Status:** Clarification

### Context

`saveAllInputs()` runs when user clicks "Done" in a detail modal or "Calculate Tax". It saves whatever is currently in the UI fields to the backend via `/tax/manual-input/2026-27`.

### Confirmed behavior

These fields are only pre-filled from source documents (Form 16, AIS) or from previously saved filing data. The UI never creates data from nothing — it either:
- Auto-fills from Form 16/AIS parsing
- Restores from saved filing (on return visit)
- Accepts user manual entry

So `saveAllInputs()` writing "intermediate" data is actually correct — it's saving the source-populated or user-entered values. No action needed unless we see data corruption bugs.

**Action:** No fix required. Add a comment in the code clarifying this behavior.

---

## 10. Reconciliation via Agent Only

**Priority:** N/A  
**Decision:** Agent handles reconciliation

### Context

Server-side reconciler (`tax/reconciler.py`) is a stub. Reconciliation between Form 16 and AIS is handled by Arth during the conversational flow:
1. Agent calls `tax_get_source_data` to see both sources
2. Compares them and flags discrepancies in chat
3. User confirms or corrects
4. Agent calls `tax_update_filing` with resolved values

This is intentionally agent-driven — the agent has context about the user's situation and can ask clarifying questions. A server-side reconciler would be less flexible.

**Action:** Add a comment in `tax/reconciler.py` documenting this decision. Keep the stub for potential future use (automated pre-checks) but don't invest in building it now.

---

## 11. Broker / Capital Gains Upload

**Priority:** P1  
**Status:** Not started  
**Location:** `src/ui/pages/tax.html`, new connector needed

### Problem

The broker card shows "Coming soon" and is disabled. Users with equity/MF capital gains must:
- Rely on AIS data (which only has aggregate amounts, no per-ISIN detail)
- Manually enter CG amounts
- Can't populate Schedule 112A (per-ISIN LTCG transactions) at all

### What to build

1. **Accept broker statement uploads** — enable the broker card upload zone
2. **Parse common formats:**
   - Zerodha Console: "Tax P&L" download (Excel)
   - Groww: Capital gains statement (PDF/Excel)
   - CAMS/KFintech: "Capital Gains Statement" for mutual funds (PDF)
   - Generic CSV with columns: ISIN, Buy Date, Sell Date, Buy Price, Sell Price, Quantity

3. **Extract per-transaction data** for Schedule 112A:
   - ISIN code, security name
   - Purchase date and cost
   - Sale date and value
   - Holding period (auto-classify STCG/LTCG)
   - Grandfathering for pre-2018 equity

4. **Populate `capital_gains.equity_transactions`** list for ITR-2 builder

### Files to create/modify

- Create: `src/finagent/connectors/broker_pnl.py` (connector with format detection)
- Modify: `src/ui/pages/tax.html` — enable broker upload zone
- Modify: `src/ui/static/js/tax.js` — handle broker upload similar to other_docs
- Modify: `src/finagent/api/tax.py` — register broker connector
- Create: `src/tests/tax/test_broker_connector.py`

### Phase approach

- Phase 1: Accept generic PDF/XLSX via existing `upload-other` endpoint (already works)
- Phase 2: Build Zerodha-specific parser (most common broker for Arth's audience)
- Phase 3: Add Groww and CAMS parsers

---

## 12. Tab/Progress State Persistence

**Priority:** P1  
**Status:** Not started  
**Location:** `src/ui/static/js/tax.js`

### Problem

When a user leaves and returns to the tax page, they always start at the Documents tab. There's no memory of where they were in the flow. Data persists (API reloads it), but position doesn't.

### Solution

Use `sessionStorage` (or `localStorage` for cross-session persistence) to save:
1. **Current tab** — restore on page load
2. **Completed steps** — which tabs have been fully filled
3. **Upload status** — so the document gate check works without re-querying badges

```javascript
// On tab switch
function switchTaxTab(tab) {
  // ... existing logic ...
  sessionStorage.setItem('arth_tax_current_tab', tab);
}

// On page load
function restoreTaxState() {
  const savedTab = sessionStorage.getItem('arth_tax_current_tab');
  if (savedTab && _hasRequiredDocs()) {
    switchTaxTab(savedTab);
  }
}
```

Also persist upload completion status:
```javascript
// After successful upload
localStorage.setItem('arth_tax_docs_uploaded', JSON.stringify({
  form16: true, ais: true, timestamp: Date.now()
}));
```

### Files to modify

- `src/ui/static/js/tax.js` — add state save/restore logic, call `restoreTaxState()` on DOMContentLoaded

---

## 13. AIS DOB Format Validation

**Priority:** P2  
**Status:** Not started  
**Location:** `src/ui/static/js/tax.js`

### Problem

The AIS upload requires DOB in `dd/mm/yyyy` format for password construction. The UI input allows free-text entry with `maxlength="10"`. Users might enter:
- `15/06/1990` ✓
- `15-06-1990` (wrong separator)
- `1990-06-15` (ISO format)
- `June 15, 1990` (completely wrong)

The existing `_isValidDOB()` function validates after stripping non-digits, which handles separators correctly. But there's no format hint or auto-formatting.

### Fix

1. **Add auto-format on input** — as user types digits, insert `/` separators:
   ```javascript
   // Input: 15061990 → Display: 15/06/1990
   dobField.addEventListener('input', (e) => {
     let digits = e.target.value.replace(/[^0-9]/g, '').slice(0, 8);
     if (digits.length > 4) digits = digits.slice(0,2) + '/' + digits.slice(2,4) + '/' + digits.slice(4);
     else if (digits.length > 2) digits = digits.slice(0,2) + '/' + digits.slice(2);
     e.target.value = digits;
   });
   ```

2. **Show format hint** — add placeholder text: `"DD/MM/YYYY (e.g. 15/06/1990)"`

3. **Cross-validate against Form 16** — if Form 16 was uploaded first and PAN/DOB extracted, show a hint: "From Form 16: 15/06/1990 — confirm this matches your IT portal login."

### Files to modify

- `src/ui/static/js/tax.js` — add DOB auto-formatter, cross-validation hint
- `src/ui/pages/tax.html` — update placeholder text

---

## 14. Require Both Form 16 + AIS Before Proceeding

**Priority:** N/A  
**Decision:** Already implemented

The existing `_hasRequiredDocs()` gate already checks that both Form 16 and AIS badges show "Uploaded" before allowing tab navigation. This is working correctly.

**No action needed.**

---

## 15. House Property UI → Backend Round-Trip Fix

**Priority:** P1  
**Status:** Not started  
**Location:** `src/ui/static/js/tax.js`, `src/finagent/api/tax.py`

### Problem

`saveHouseDetailAndClose()` POSTs to `/tax/house-property/2026-27`, but when `prefillIncomeFields()` runs (on Income tab visit), it loads from `/tax/summary/2026-27` which deserializes the full filing. If the house property save hasn't been fully processed or the `_incomePrefilledOnce` flag is already set, the HP data might not appear.

Additionally, `_incomePrefilledOnce = true` means the income tab only pre-fills once per page load. If the user adds house property data after first visiting the Income tab, the summary tiles won't update unless they reload.

### Fix

1. **After saving house property, update the in-memory state:**
   ```javascript
   async function saveHouseDetailAndClose() {
     _collectHousePropertiesFromDOM();
     await fetch('/tax/house-property/2026-27', {
       method: 'POST',
       headers: { 'Content-Type': 'application/json' },
       body: JSON.stringify({ house_properties: _houseProperties }),
     });
     closeHouseDetail();
     _syncHouseSummaryFromDetail();  // Already updates UI from _houseProperties
   }
   ```

2. **Allow income fields to refresh** — reset `_incomePrefilledOnce` when returning to the Income tab from a modal save:
   ```javascript
   // After any detail modal "Done" that changes data:
   function invalidateIncomePrefill() {
     _incomePrefilledOnce = false;
   }
   ```
   
   Or better: only re-fetch the specific section that changed, not the entire prefill.

3. **Ensure `/tax/house-property/{ay}` endpoint properly saves to the filing** and the next `/tax/summary/{ay}` call returns the updated data.

### Files to modify

- `src/ui/static/js/tax.js` — invalidate prefill flag after HP save, or do targeted refresh
- Verify `src/finagent/api/tax.py` `/tax/house-property/{ay}` endpoint saves correctly (it does — creates `HousePropertyEntry` objects on the filing)

---

## 16. Add Loading States for Async Operations

**Priority:** P1  
**Status:** Not started  
**Location:** `src/ui/static/js/tax.js`, `src/ui/pages/tax.html`

### Problem

Several async operations have no loading indicator:
- `prefillPersonalInfo()` — personal info tab appears empty briefly
- `prefillIncomeFields()` — income cards show "—" then suddenly populate
- `prefillDeductions()` — same as above
- `computeAndShowSummary()` — button says "Computing..." but tab content is empty
- `loadSummary()` — summary tab is blank while fetching

### Solution

Add a lightweight skeleton/loading pattern:

1. **Tab-level loading** — when switching to a tab that needs async data, show a shimmer:
   ```javascript
   function showTabLoading(tabId) {
     const panel = $(`tab-${tabId}`);
     panel.insertAdjacentHTML('afterbegin', 
       '<div id="tab-loading-indicator" class="animate-pulse space-y-4 p-6">' +
       '<div class="h-4 bg-gray-200 rounded w-3/4"></div>' +
       '<div class="h-4 bg-gray-200 rounded w-1/2"></div>' +
       '</div>');
   }
   function hideTabLoading() {
     const el = $('tab-loading-indicator');
     if (el) el.remove();
   }
   ```

2. **Compute button** — already has "Computing..." text, but also show a spinner icon and disable interaction with the summary tab until done.

3. **Detail modal "Done" buttons** — brief disable + spinner while `saveAllInputs()` runs.

### Files to modify

- `src/ui/static/js/tax.js` — add `showTabLoading`/`hideTabLoading`, wrap async prefill calls
- `src/ui/static/css/tax.css` — shimmer/pulse animation (can use Tailwind's `animate-pulse`)

---

## 17. Expand tax_update_filing MCP Tool Input Types

**Priority:** P1  
**Status:** Not started  
**Location:** `src/finagent/mcp_server/tools/tax_tools.py`

### Problem

`tax_update_filing` only accepts 5 `input_type` values:
- `interest`, `rent`, `capital_gains`, `deductions`, `other_income`

Missing types that the agent needs:
- `salary` — to correct Form 16 values after reconciliation
- `crypto` — to add/update VDA transactions
- `freelance` — to add side income
- `winnings` — to add lottery/gaming income
- `house_property` — to add/update property details
- `tds` — to update TDS/advance tax amounts

### Fix

1. Extend `VALID_INPUT_TYPES`:
   ```python
   VALID_INPUT_TYPES = (
       "salary", "interest", "rent", "capital_gains",
       "deductions", "other_income", "crypto", "freelance",
       "winnings", "house_property", "tds",
   )
   ```

2. Add mapping logic in `_apply_manual_input()` for each new type:
   ```python
   elif input_type == "salary":
       if "gross_salary" in values:
           filing.salary.gross_salary = float(values["gross_salary"])
       # ... etc for all salary fields
   
   elif input_type == "crypto":
       if "sale_value" in values:
           filing.crypto_income.sale_value = float(values["sale_value"])
       if "cost" in values:
           filing.crypto_income.cost_of_acquisition = float(values["cost"])
   
   elif input_type == "freelance":
       if "gross_receipts" in values:
           filing.freelance_income.gross_receipts = float(values["gross_receipts"])
       if "expenses" in values:
           filing.freelance_income.expenses = float(values["expenses"])
   
   elif input_type == "winnings":
       if "total" in values:
           filing.winnings_income.total = float(values["total"])
   
   elif input_type == "tds":
       if "tds_salary" in values:
           filing.tds_salary = float(values["tds_salary"])
       if "tds_non_salary" in values:
           filing.tds_non_salary = float(values["tds_non_salary"])
       if "advance_tax" in values:
           filing.advance_tax_paid = float(values["advance_tax"])
       if "self_assessment_tax" in values:
           filing.self_assessment_tax_paid = float(values["self_assessment_tax"])
   ```

3. Update `_unconfirm_for_input_type()` mapping to include new types.

4. Update the tool description to document all valid input types and their field names.

### Files to modify

- `src/finagent/mcp_server/tools/tax_tools.py` — extend `VALID_INPUT_TYPES`, `_apply_manual_input()`, `_unconfirm_for_input_type()`, tool description
- `agent/arth-test/skills/tax-filing/SKILL.md` — update manual input examples to show new types

---

## 18. Mobile Responsiveness

**Priority:** P3 (second version)  
**Status:** Deferred

### Notes for future

- Detail modals (salary, interest, CG, house property, deductions, taxes paid) use `w-full h-full sm:h-auto sm:max-w-2xl`. On mobile, these are full-screen which works, but nested accordions within them are cramped.
- The tab pill bar overflows horizontally on small screens — already has `overflow-x-auto no-scrollbar` which is acceptable.
- The chat sidebar is fixed-position on mobile, which works but competing for screen real estate with modals could be an issue during verification.
- jsPDF CDN dependency for verification report PDF won't work on some corporate networks.

**Action:** Defer to v2. Current mobile experience is functional (viewport meta is set, Tailwind responsive classes are used). Full mobile optimization needs design work.

---

## Execution Order

Recommended sequence for implementation:

1. **#3** — Fix ITR-1 builder personal info (15 min, bug fix)
2. **#17** — Expand tax_update_filing input types (30 min, agent capability)
3. **#1** — Add validator module (2-3 hours, unblocks #7)
4. **#15** — Fix house property round-trip (30 min, data correctness)
5. **#5** — Make "Verify with Arth" intuitive (1-2 hours, UX)
6. **#6** — Add flow guidance (1-2 hours, UX)
7. **#16** — Loading states (1 hour, polish)
8. **#12** — Tab state persistence (30 min, QoL)
9. **#13** — AIS DOB validation (30 min, error prevention)
10. **#4** — AIS password management (2-3 hours, reliability)
11. **#11** — Broker/CG upload (multi-day, new feature)
12. **#7** — Validated status (15 min, once #1 is done)
13. **#8** — Validation error navigation (1 hour, nice to have)
