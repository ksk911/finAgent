# Proposal: Unified Document Upload via Chat

**Status:** Proposal  
**Author:** Arth team  
**Date:** 2026-05-27

---

## Problem

Today Arth has a single upload button that only accepts CAS (mutual fund) PDFs. Users with insurance policies, loan agreements, salary slips, or tax documents have no way to share them with Arth — they must describe everything manually in chat. This creates friction and limits how much context the agent has.

There is also no confirmation step — CAS data is saved silently without the user verifying what was extracted.

---

## Proposal

Replace the separate upload button with a **unified file attachment in the chat input**. Any PDF can be attached. The agent extracts structured data, presents it to the user for confirmation, and saves only after the user says yes.

No document-type differentiation at the UI level. One mental model: attach a document, review what Arth found, confirm.

---

## User Experience

```
User attaches insurance_policy.pdf and types "save my insurance details"

Arth: I've read your policy. Here's what I found:

  Type:          Term Life Insurance
  Insurer:       HDFC Life
  Sum Assured:   ₹1,00,00,000
  Annual Premium: ₹12,400
  Policy Term:   30 years
  Nominee:       Spouse

  Does this look right? Reply "yes" to save, or correct anything.

User: yes

Arth: Saved. Your term cover is now ₹1 crore. 
      Note: this covers only 4x your annual income — 
      standard recommendation is 10x. Want me to search for better options?
```

---

## Architecture

```
User attaches PDF + types message in chat
      ↓
POST /chat/stream  {query, file (optional), password (optional)}
      ↓
FastAPI: extract text from PDF
  ├── CAS PDF (detected by keywords) → casparser → structured MFHolding list
  └── Other PDF → pdfplumber → raw text (first 15 pages max)
      ↓
Build prompt:
  <document type="insurance" filename="policy.pdf">
  {extracted text or structured data}
  </document>
  User: save my insurance details
      ↓
Agent (Claude) uses pdf-extract skill:
  → Identifies document type
  → Extracts structured fields
  → Presents to user for confirmation
      ↓
User confirms → agent calls profile_collect or reconcile_and_save
      ↓
Saved to user_assets
```

---

## Document Types Supported

| Document | Extraction method | Saved to |
|----------|------------------|---------|
| CAS (CAMS/KFintech MF statement) | casparser (structured) | `user_assets(mf)` via `reconcile_and_save` |
| Term/health insurance policy | pdfplumber + LLM | `user_assets(insurance)` via `profile_collect` |
| Loan agreement / sanction letter | pdfplumber + LLM | `user_assets(loan)` via `profile_collect` |
| Salary slip | pdfplumber + LLM | `user_assets(income)` via `profile_collect` |
| Form 16 / TDS certificate | pdfplumber + LLM | `user_assets(income)` + tax fields |
| NPS statement | pdfplumber + LLM | `user_assets(nps)` via `profile_collect` |
| EPF passbook | pdfplumber + LLM | `user_assets(epf_ppf)` via `profile_collect` |

---

## Files

### New files

| File | Purpose |
|------|---------|
| `src/finagent/connectors/pdf_extractor.py` | General PDF → text. Routes CAS to casparser, others to pdfplumber. Returns `{type, text, structured_data}` |
| `agent/arth/skills/pdf-extract/SKILL.md` | Skill: how to extract fields from each document type, confirmation protocol, what to save where |
| `agent/arth-test/skills/pdf-extract/SKILL.md` | Mirror of above |

### Modified files

| File | Change | Side effects |
|------|--------|-------------|
| `src/finagent/api/chat.py` | Accept optional `file: UploadFile` + `password: str` in `/chat/stream`. Extract text, prepend as `<document>` block to prompt | Multipart form instead of form-encoded — UI must send `multipart/form-data` |
| `src/ui/pages/app.html` | Add paperclip attachment button to chat input. Show filename chip when file selected. Send as `multipart/form-data` | Minor UI change, no backend impact |
| `src/finagent/api/holdings.py` | `/upload` endpoint internally calls `pdf_extractor.py` instead of casparser directly. Keeps backward compat | Refactor only, same behaviour |
| `agent/arth/agent.json` | Add `pdf-extract` skill to resources (already covered by `skill://__AGENT_DIR__/skills/*/SKILL.md` glob) | No change needed if glob already covers it |

### Files NOT touched

| File | Why |
|------|-----|
| `src/finagent/storage/` | `user_assets` table and all ops unchanged |
| `src/finagent/mcp_server/tools/profile_collect.py` | Agent calls this after confirmation — no change |
| `src/finagent/connectors/cams.py` | Wrapped by `pdf_extractor.py`, not replaced |

---

## pdf_extractor.py design

```python
def extract(file_path: Path, password: str = "") -> dict:
    """
    Returns:
      {
        "doc_type": "cas" | "insurance" | "loan" | "salary" | "tax" | "nps" | "epf" | "unknown",
        "text": str,                    # raw text for LLM (non-CAS)
        "structured": list | dict | None  # parsed data for CAS
      }
    """
```

Document type detection — keyword scan of first 2000 chars:

| Keywords | Type |
|----------|------|
| "consolidated account statement", "folio" | `cas` |
| "sum assured", "policy number", "premium" | `insurance` |
| "loan account", "outstanding principal", "emi schedule" | `loan` |
| "salary slip", "gross salary", "net pay" | `salary` |
| "form 16", "tds certificate", "section 192" | `tax` |
| "nps", "permanent retirement account", "pran" | `nps` |
| "epf", "provident fund", "uan" | `epf` |

---

## pdf-extract skill

```yaml
---
name: pdf-extract
description: Use when the user attaches or uploads a document (PDF, statement, policy,
  salary slip, loan letter). Extract structured financial data from the document,
  present it clearly for the user to verify, and save only after explicit confirmation.
  Never save without the user saying yes.
---
```

Skill body covers:
- Field extraction guide per document type
- Confirmation message format (table of extracted fields)
- What tool to call after confirmation (`profile_collect` or `reconcile_and_save` for CAS)
- How to handle partial extraction ("I found X but couldn't read Y — can you confirm?")
- Password-protected PDFs ("This PDF is password-protected. What's the password?")

---

## Confirmation protocol

The agent always presents extracted data in a table before saving:

```
I found the following in your document:

| Field          | Value              |
|----------------|--------------------|
| Type           | Term Life          |
| Sum Assured    | ₹1,00,00,000       |
| Annual Premium | ₹12,400            |
| Policy Term    | 30 years           |

Reply "yes" to save, or tell me what to correct.
```

On "yes" → agent calls `profile_collect(user_id=..., assets=[{...}])`  
On correction → agent updates the field and re-presents  
On "no" / "cancel" → agent discards, nothing saved

---

## Context hash integration

After the agent saves via `profile_collect`, the context hash changes. On the next turn, `chat.py` prepends `<fyi>Insurance data saved: term_cover=₹1Cr</fyi>` so the agent is aware of the updated profile going forward.

---

## Risks and mitigations

| Risk | Mitigation |
|------|-----------|
| LLM extracts wrong fields | Confirmation step — user verifies before save |
| Large PDF (50+ pages) exceeds context | Extract first 15 pages only; for CAS use casparser (no LLM needed) |
| Password-protected non-CAS PDFs | Agent asks for password in chat; re-extract with password |
| pdfplumber fails on scanned PDFs | Detect image-only PDF, tell user "This appears to be a scanned document — I can't read it yet" |
| Existing `/upload` button breaks | Keep it, route internally through `pdf_extractor.py` |
| User uploads wrong file type | Validate `.pdf` extension; return friendly error for other types |
| Sensitive data in PDF sent to LLM | Already the case for CAS today; document in privacy policy |

---

## Implementation order

1. `src/finagent/connectors/pdf_extractor.py` — general extractor + type detection
2. Refactor `src/finagent/api/holdings.py` to use `pdf_extractor.py`
3. `src/finagent/api/chat.py` — accept file upload, prepend `<document>` block
4. `src/ui/pages/app.html` — attachment button + multipart form
5. `agent/arth/skills/pdf-extract/SKILL.md` + mirror to `arth-test`
6. Reinstall agent configs
7. Test: CAS PDF → same behaviour as today
8. Test: insurance PDF → agent extracts, confirms, saves
9. Test: unknown PDF → agent says "I couldn't identify this document type"

---

## Out of scope

- OCR for scanned PDFs (image-only)
- Non-PDF formats (Excel, CSV, images)
- Bulk upload (multiple files at once)
- Document storage / retrieval (PDFs are not stored, only extracted data)
