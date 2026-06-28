# Tax Module Redesign Plan

## Problem Statement

The current tax module has accumulated design debt that causes real bugs (salary doubling) and blocks clean feature development. Core issues:

1. **Auto-assembly writes to TaxFiling at upload AND compute time** — same data gets processed through different code paths with different serialization formats, causing dedup failures (salary ~2x bug)
2. **No clean separation between raw extraction and working filing** — connectors, assembler, API, and MCP tools all write to TaxFiling through different entry points with different shapes
3. **Agent can't edit salary/TDS/personal info** — hardcoded as read-only, so parser errors are uncorrectable
4. **TaxFiling is a flat god-model** (978 lines) — salary, deductions, capital gains, personal info, computation results, ITR JSON, validation errors, section confirmations all in one object
5. **5 packages are pure import-forwarding shims** — assembler.py, reconciler.py, regime_optimizer.py, compute_engine/__init__, output/__init__
6. **ITR builders live inside engine/** — serialization mixed with computation
7. **No document deduplication** — uploading the same PDF twice creates two DB records, both get assembled

## Target Design

```
Upload PDF/JSON → Connector parses → RawExtraction (immutable, per-doc)
                                          ↓
                    User clicks "Verify" → Agent reads all RawExtractions
                                          ↓
                    Agent fills TaxFiling via MCP tools (all sections editable)
                    Agent cross-checks sources, asks user about conflicts
                    Agent confirms each section
                                          ↓
                    User clicks "Compute" → Engine reads TaxFiling
                                          ↓
                    Old/New regime computation → TaxComputation results
                                          ↓
                    User clicks "Generate" → Validate → Build ITR JSON
```

Two clean objects:
- **RawExtraction** — immutable per-document extraction. Has employer TAN, name, all parsed fields. Agent reads, never writes.
- **TaxFiling** — the working filing. Fully editable by agent AND user (via UI). Structured sub-models. Engine computes from this.

## Architecture Layers

```
┌─────────────────────────────────────────────────────┐
│  INTERFACE                                          │
│  ┌──────────────┐    ┌──────────────┐               │
│  │ api/tax.py   │    │ tax_server.py│               │
│  │ (REST — UI)  │    │ (MCP — Agent)│               │
│  └──────┬───────┘    └──────┬───────┘               │
│         │  parse request    │  parse tool input      │
│         │  format response  │  format tool output    │
│         │  ZERO logic       │  ZERO logic            │
└─────────┼───────────────────┼───────────────────────┘
          ▼                   ▼
┌─────────────────────────────────────────────────────┐
│  APPLICATION — tax/service.py                       │
│                                                     │
│  update_section()    confirm_section()               │
│  compute_filing()    generate_itr()                  │
│  start_filing()      check_deductions()              │
│  get_source_data()   get_schema()                    │
│                                                     │
│  Every operation: validate → mutate → persist        │
│  Single code path for both UI and agent              │
└──────────────────────┬──────────────────────────────┘
                       │
          ┌────────────┼────────────┐
          ▼            ▼            ▼
┌──────────────┐ ┌──────────┐ ┌──────────────────┐
│ DOMAIN       │ │ ENGINE   │ │ INFRASTRUCTURE   │
│ models/      │ │ engine/  │ │ storage/tax_ops  │
│  tax.py      │ │ builders/│ │                  │
│  extraction.py│ │ validate/│ │ save_tax_filing  │
│              │ │ gate.py  │ │ get_tax_filing   │
│ TaxFiling    │ │ optimize │ │ save_tax_document│
│ RawExtraction│ │ reconcile│ │ list_tax_documents│
│ SectionStatus│ │          │ │                  │
└──────────────┘ └──────────┘ └──────────────────┘
```

**Rules:**
- Interface layer NEVER calls storage directly — always goes through service
- Interface layer NEVER mutates domain models — service does it
- Service calls storage after every mutation — TaxFiling auto-saved after each tool/API call
- Engine is pure: takes TaxFiling + config, returns results. No DB, no side effects.
- Domain models validate themselves (Pydantic) — service doesn't re-validate field types/ranges

**Current violations (to fix):**
- `api/tax.py` calls `save_tax_filing()` directly in upload, personal-info, house-property endpoints (~8 sites)
- `api/tax.py` has `_apply_form16_to_filing()` — business logic in interface layer
- `tax_tools.py` has `_apply_manual_input()` (500 lines) — business logic in interface layer
- `api/tax.py:28` imports `compare_regimes` directly instead of going through service

## Gap Analysis — What Exists vs What's Needed

### What's in good shape (keep as-is)
- `engine/calculator.py` — clean dispatcher, loads slabs from JSON config
- `engine/old_regime.py`, `engine/new_regime.py` — self-contained regime computation, reads from config
- `engine/common.py` — pure math (slab tax, surcharge, cess, rebate)
- `validate/validator.py` — filing-level + JSON schema validation
- `validate/cbdt_rules_itr1.py` — 533 lines of ITR-1 business rules
- `validate/result.py` — clean ValidationResult + ValidationIssue models
- `compute_engine/gate.py` — confirmed-data gate (preview vs final mode)
- `tax_server.py` — thin MCP tools delegating to service.py
- `service.py` — shared backend surface (compute_filing, generate_itr, update_field, confirm_section)
- `contracts.py` — Pydantic boundary validation (FieldUpdate, SectionConfirmInput)
- `data/*.json` — slab configs, CBDT schemas

### What needs rework

| Area | Current | Problem | Target |
|------|---------|---------|--------|
| **RawExtraction model** | `extraction_json` — untyped JSON blob, different shape per upload path (UI vs MCP) | Dedup fails, salary doubles | Typed Pydantic model per doc_type with shared base |
| **TaxFiling model** | 978-line flat model, income + computation + ITR JSON + confirmations all in one | God object, hard to extend | Split into sub-models, computation results separate |
| **Assembly** | `io/assemble()` runs at upload AND compute, mutates filing directly | Double-assembly = double salary | Delete. Agent fills filing. No auto-assembly. |
| **Upload path** | `api/tax.py` calls `_apply_form16_to_filing()` + `assemble()` inline | Filing gets written before agent reviews | Upload only saves RawExtraction. Stop. |
| **Salary/TDS editability** | `_EDIT_GUIDE` says `tool: None` | Agent can't fix parser errors | All sections editable |
| **Personal info** | No MCP tool, builders hardcode placeholder email | Export gate always fails from agent path | MCP tool + service function |
| **Connectors** | Return typed dataclasses (Form16Result) but API serializes to untyped JSON for storage | Shape mismatch between typed and stored forms | Connectors return Pydantic models, stored as model_dump() |
| **Document dedup** | `save_tax_document` has no dedup — same PDF uploaded twice = two DB records | Both get assembled, values double | Dedup on (user_id, ay, doc_type, employer_tan/filename hash) |
| **Shims** | 3 backward-compat re-export files | Dead weight | Delete, update 3 import sites |
| **Package structure** | compute_engine/ wraps engine/, output/ wraps engine/builders | Unnecessary indirection | Flatten: engine/ for math, builders/ for serialization |
| **ITR-2 CBDT rules** | Stub (returns one warning) | Portal rejects our JSON | Implement (separate effort) |

---

## Phased Implementation

### Phase 1: RawExtraction model + clean upload (fixes salary doubling bug)

**Goal:** Upload only produces a typed, immutable extraction. No auto-writing to TaxFiling.

**1A. Define typed RawExtraction models**

New file: `models/extraction.py`

```python
class ExtractedEmployer(BaseModel):
    """One employer's data from a Form 16."""
    employer_name: str = ""
    employer_tan: str = ""
    employer_address: str = ""
    employee_name: str = ""
    employee_pan: str = ""
    assessment_year: str = ""
    period_from: str = ""
    period_to: str = ""
    gross_salary: float = 0
    perquisites: float = 0
    profits_in_lieu: float = 0
    hra_exemption: float = 0
    lta_exemption: float = 0
    other_exemptions: float = 0
    standard_deduction: float = 0
    professional_tax: float = 0
    entertainment_allowance: float = 0
    tds_deducted: float = 0
    salary_breakup: list[dict] = Field(default_factory=list)
    # Deductions claimed by employer
    section_80c: float = 0
    health_insurance: float = 0

class ExtractedAIS(BaseModel):
    """Parsed AIS data — government's view of income + taxes."""
    salary_entries: list[dict] = Field(default_factory=list)
    interest_entries: list[dict] = Field(default_factory=list)
    dividend_entries: list[dict] = Field(default_factory=list)
    capital_gains_entries: list[dict] = Field(default_factory=list)
    tds_entries: list[dict] = Field(default_factory=list)
    advance_tax_paid: float = 0
    self_assessment_tax_paid: float = 0

class ExtractedBankInterest(BaseModel):
    """Parsed bank interest certificate."""
    bank_name: str = ""
    savings_interest: float = 0
    fd_interest: float = 0
    rd_interest: float = 0

class ExtractedCapitalGains(BaseModel):
    """Parsed capital gains statement (CAMS/KFintech/broker)."""
    source: str = ""  # "cams", "kfintech", "zerodha", etc.
    equity_stcg: float = 0
    equity_ltcg: float = 0
    mf_stcg: float = 0
    mf_ltcg: float = 0
    debt_stcg: float = 0
    debt_ltcg: float = 0
    fno_profit: float = 0
    fno_turnover: float = 0
    transactions: list[dict] = Field(default_factory=list)

class ExtractedGenericDoc(BaseModel):
    """Parsed generic document (raw text + tables)."""
    text: str = ""
    tables: list[dict] = Field(default_factory=list)
    sheets: list[dict] = Field(default_factory=list)

class RawExtraction(BaseModel):
    """Wrapper — the immutable per-document extraction stored in DB."""
    doc_type: str  # form16, ais, bank_interest, capital_gains, generic
    filename: str
    confidence: float = 0.0
    # Exactly one of these is populated based on doc_type:
    form16: ExtractedEmployer | None = None
    ais: ExtractedAIS | None = None
    bank_interest: ExtractedBankInterest | None = None
    capital_gains: ExtractedCapitalGains | None = None
    generic: ExtractedGenericDoc | None = None
```

All fields the parser can extract go here. Typed, validated, immutable after save.

**1B. Update connectors to return these models**

Each connector's `parse()` returns the appropriate typed model. Thin adapter if needed — the existing dataclasses map 1:1 to these Pydantic models.

- `Form16Connector.parse()` → returns `ExtractedEmployer` (one per employer in the PDF)
- `AISConnector.parse()` → returns `ExtractedAIS`
- `BankInterestConnector.parse()` → returns `ExtractedBankInterest`
- etc.

**1C. Update upload to only save RawExtraction**

`api/tax.py` upload handler:
```python
# BEFORE: parse → save_tax_document → _apply_form16_to_filing → assemble
# AFTER:  parse → build RawExtraction → save_tax_document (typed) → DONE
```

- Remove `_apply_form16_to_filing()` call (line 100-101)
- Remove `_apply_ais_to_filing()` call (line 103-105, already no-op)
- Store `RawExtraction.model_dump()` as `extraction_json`
- **No writing to TaxFiling at upload time**

**1D. Document deduplication**

`save_tax_document()` — before inserting, check for existing doc with same (user_id, ay, doc_type, employer_tan or filename). If found, update instead of insert. Prevents same Form 16 uploaded twice from creating two records.

**1E. Remove auto-assembly at compute time**

`service.py:179-185` — remove the `assemble()` call from `compute_filing()`. Compute operates on what's in TaxFiling. If agent hasn't placed numbers, they're zero.

**1F. Delete assembler**

- Delete `tax/io/__init__.py` (assemble, apply_form16)
- Delete `tax/assembler.py` (shim)
- Remove imports from service.py, api/tax.py, tax_tools.py

**Files changed:** `models/extraction.py` (new), `api/tax.py`, `service.py`, connectors, `storage/tax_ops.py`
**Files deleted:** `tax/io/__init__.py`, `tax/assembler.py`
**Bug fixed:** Salary doubling — no more double-assembly.

---

### Phase 2: Make TaxFiling fully editable + agent Verify flow

**Goal:** Agent can read raw extractions, fill every field on TaxFiling, and confirm sections. Minimal tool surface — two tools for reading and writing the filing.

**2A. Unified MCP tool surface for TaxFiling**

Replace all current read/write tools with two:

**Tool 1: `tax_get_schema(section?)`**

Returns the full TaxFiling structure or one section. For each section: field names, current values, types (float/str/bool), and `status` (none/unconfirmed/confirmed_ai/confirmed_user).

```
# Full schema
tax_get_schema()
→ {
    "salary": {
      "status": "unconfirmed",
      "fields": {"gross_salary": 1800000, "employer_name": "Acme", "tds_deducted": 180000, ...}
    },
    "interest": {
      "status": "none",
      "fields": {"savings_interest": 0, "fd_interest": 0, ...}
    },
    "personal_info": {
      "status": "none",
      "fields": {"name": "", "pan": "", "aadhaar": "", ...}
    },
    ...
  }

# One section
tax_get_schema(section="salary")
→ {"status": "unconfirmed", "fields": {"gross_salary": 1800000, ...}}
```

Agent uses this to: see what's filled, what's confirmed, what's missing, what field names exist.

**Tool 2: `tax_update_section(section, fields)`**

Edits any section by name. Accepts both float and string values — one tool for salary, interest, deductions, personal_info, taxes_paid, everything.

```
# Set salary fields
tax_update_section(section="salary", fields={"gross_salary": 1800000, "hra_exemption": 240000})

# Set personal info
tax_update_section(section="personal_info", fields={"pan": "ABCDE1234F", "name": "Suraj Jha"})

# Set TDS
tax_update_section(section="taxes_paid", fields={"tds_salary": 180000, "advance_tax_paid": 10000})
```

Rules:
- `section` must be a valid sub-model name (validated against a registry)
- `fields` — only keys that exist on the sub-model are accepted, rest rejected
- Setting any field automatically sets `status = UNCONFIRMED` on that section
- Type coercion: floats stay float, strings stay string, validated per field

Service implementation:
```python
def update_section(user_id, ay, section, fields):
    filing = get_tax_filing(user_id, ay)
    sub_model = _get_sub_model(filing, section)  # getattr by section→model_path mapping
    for field, value in fields.items():
        if not hasattr(sub_model, field):
            raise ValueError(f"Unknown field '{field}' in section '{section}'")
        setattr(sub_model, field, _coerce(sub_model, field, value))
    sub_model.status = SectionStatus.UNCONFIRMED
    save_tax_filing(filing)
    return filing
```

**What this replaces:**

| Old (current) | New |
|---------------|-----|
| `tax_update_field(section, field, value)` — one field, float only | `tax_update_section(section, fields)` — bulk, any type |
| `tax_update_filing(input_type, values)` — 500 lines of inline field routing in tax_tools.py | Same `tax_update_section` — section name routes directly |
| `tax_update_personal_info` (proposed) | `tax_update_section(section="personal_info", ...)` |
| `tax_get_schema(section?)` | Same — just returns cleaner data with status |
| `_EDIT_GUIDE` in schema.py | Not needed — every section is editable, tool is the same |
| `SECTION_FIELD_MAP` for validation | Still used — maps section name → sub-model path + valid fields |
| `FieldUpdate` contract | Replaced by `SectionUpdate` contract (section + fields dict) |

New contract:
```python
class SectionUpdate(BaseModel):
    """Update one section of the TaxFiling."""
    model_config = ConfigDict(extra="forbid")
    section: str
    fields: dict[str, Any]

    @field_validator("section")
    @classmethod
    def _section_valid(cls, v):
        if v not in SECTION_REGISTRY:
            raise ValueError(f"Unknown section '{v}'. Valid: {', '.join(SECTION_REGISTRY)}")
        return v
```

**2B. Confirm section tool (simplified)**

With section-level status, confirmation is just a status transition:

```
# Agent confirms after verifying
tax_confirm_section(section="salary", level="ai", note="Verified against Form 16")

# User confirms from UI
tax_confirm_section(section="salary", level="user")
```

Service: set `sub_model.status = CONFIRMED_AI` or `CONFIRMED_USER`, set `status_note` and `status_at`.

No more per-field `FieldJudgement`. No more coverage check ("every non-zero field must have a judgement"). Just set the status.

**2C. Verify button + agent steering**

UI (`tax.html`): "Verify with Arth" button. Sends pre-built prompt to `POST /chat/stream` with `agent=arth-tax`:

```
Review all uploaded tax documents for AY 2026-27. Read the source data,
place numbers on my filing, cross-check sources, ask me about conflicts,
and confirm each section.
```

Agent workflow:
1. `tax_get_source_data` — read all raw extractions
2. `tax_get_schema` — see current filing state + status of each section
3. For each source doc: read numbers → `tax_update_section` to place them
4. Cross-check: Form 16 salary vs AIS salary, flag mismatches to user
5. `tax_confirm_section(level="ai")` per section after verifying
6. Report: "5 sections verified, 2 need your input, personal info missing PAN"

**2D. Complete MCP tool list (after redesign)**

| Tool | Purpose |
|------|---------|
| `tax_filing_start` | Create/resume a filing |
| `tax_get_schema` | Read filing structure, values, status (full or per-section) |
| `tax_get_source_data` | Read raw immutable extractions |
| `tax_update_section` | Edit any section (salary, interest, personal_info, taxes_paid, ...) |
| `tax_confirm_section` | Set section status to confirmed_ai or confirmed_user |
| `tax_compute` | Run old/new regime computation |
| `tax_generate_itr` | Validate + build ITR JSON |
| `tax_check_deductions` | Analyze unused deduction space |

8 tools total. Down from 9 on main server + 7 on tax server (with overlap).

**Files changed:** `tax_server.py`, `service.py`, `contracts.py`, `tax.html`, agent steering
**Files deleted:** `schema.py` (merged into contracts), `_EDIT_GUIDE` dict (not needed)

---

### Phase 3: Redesign TaxFiling — section-level status on sub-models

**Goal:** Each sub-model carries its own confirmation status. Status lives ON the section, not in a separate dict. Confirmation lifecycle: `none` → `unconfirmed` → `confirmed_ai` → `confirmed_user`. Computation results move off the filing.

**3A. Current problems**

- Confirmation is a **separate dict** (`filing.section_confirmations`) keyed by section name. Status is implicit — either in the dict or not. No distinction between "agent placed data" vs "user verified" vs "N/A".
- `PersonalInfo` has its own separate `confirmed_sections: list[str]` — different mechanism.
- `TaxFiling` is 60+ fields mixing input data, derived computation results, ITR JSON, and validation errors.
- `get_unconfirmed_sections()` + `get_unconfirmed_personal_sections()` are two different methods with different logic.
- `SectionConfirmation` requires per-field `FieldJudgement` — heavy for the agent, overkill for user-confirmed.

**3B. Section status enum**

```python
class SectionStatus(str, Enum):
    """Confirmation lifecycle for each tax section."""
    NONE = "none"                    # N/A — section has no data (all zeros)
    UNCONFIRMED = "unconfirmed"      # Agent placed data, not yet verified
    CONFIRMED_AI = "confirmed_ai"    # Agent verified against source docs
    CONFIRMED_USER = "confirmed_user"  # User explicitly confirmed
```

State transitions:
```
none ──[agent fills data]──→ unconfirmed
unconfirmed ──[agent verifies against source]──→ confirmed_ai
unconfirmed ──[user clicks confirm]──→ confirmed_user
confirmed_ai ──[user clicks confirm]──→ confirmed_user
confirmed_ai ──[data edited]──→ unconfirmed
confirmed_user ──[data edited]──→ unconfirmed
any ──[all fields become zero]──→ none
```

**3C. Status on every sub-model**

Each income/deduction sub-model gets a `status` field:

```python
class SalaryIncome(BaseModel):
    status: SectionStatus = SectionStatus.NONE
    employer_name: str = ""
    employer_tan: str = ""
    gross_salary: float = 0
    # ... all existing fields ...

class InterestIncome(BaseModel):
    status: SectionStatus = SectionStatus.NONE
    savings_interest: float = 0
    fd_interest: float = 0
    # ...

class CapitalGains(BaseModel):
    status: SectionStatus = SectionStatus.NONE
    equity_stcg: float = 0
    # ...

class Deductions(BaseModel):
    status: SectionStatus = SectionStatus.NONE
    epf_contribution: float = 0
    # ...

class PersonalInfo(BaseModel):
    status: SectionStatus = SectionStatus.NONE
    name: str = ""
    pan: str = ""
    # ...
    # DELETE: confirmed_sections: list[str]  ← replaced by status field

class TaxesPaid(BaseModel):
    """Taxes already paid — TDS, advance tax, self-assessment."""
    status: SectionStatus = SectionStatus.NONE
    tds_salary: float = 0
    tds_non_salary: float = 0
    tcs: float = 0
    advance_tax_paid: float = 0
    self_assessment_tax_paid: float = 0
```

**3D. Simplified TaxFiling**

```python
class TaxFiling(BaseModel):
    """The working filing. All sections editable by agent. Status on each sub-model."""
    user_id: int = 0
    assessment_year: str = "2026-27"
    status: str = "draft"  # draft | computed | exported

    # All sections — each carries its own SectionStatus
    personal_info: PersonalInfo = Field(default_factory=PersonalInfo)
    salary: SalaryIncome = Field(default_factory=SalaryIncome)
    employer_salaries: list[SalaryIncome] = Field(default_factory=list)
    interest_income: InterestIncome = Field(default_factory=InterestIncome)
    capital_gains: CapitalGains = Field(default_factory=CapitalGains)
    dividend_income: DividendIncome = Field(default_factory=DividendIncome)
    house_property: HouseProperty = Field(default_factory=HouseProperty)
    other_income: OtherIncome = Field(default_factory=OtherIncome)
    crypto_income: CryptoIncome = Field(default_factory=CryptoIncome)
    freelance_income: FreelanceIncome = Field(default_factory=FreelanceIncome)
    winnings_income: WinningsIncome = Field(default_factory=WinningsIncome)
    deductions: Deductions = Field(default_factory=Deductions)
    taxes_paid: TaxesPaid = Field(default_factory=TaxesPaid)

    # User preference
    preferred_regime: TaxRegime | None = None

    # --- REMOVED from filing (derived, computed on demand) ---
    # old_regime, new_regime, recommended_regime, savings_from_recommendation
    # itr_form, itr_json, validation_errors, validation_warnings
    # section_confirmations (replaced by status on each sub-model)
    # user_overridden_sections (no auto-assembly = no overrides needed)
```

**3E. Status lifecycle in service.py**

```python
# Agent places data → set to UNCONFIRMED
def update_field(user_id, ay, section, field, value):
    # ... set field value ...
    sub_model.status = SectionStatus.UNCONFIRMED
    save_tax_filing(filing)

# Agent confirms after reviewing source docs → CONFIRMED_AI
def confirm_section_ai(user_id, ay, section, summary):
    sub_model.status = SectionStatus.CONFIRMED_AI
    save_tax_filing(filing)

# User clicks confirm on UI → CONFIRMED_USER
def confirm_section_user(user_id, ay, section):
    sub_model.status = SectionStatus.CONFIRMED_USER
    save_tax_filing(filing)

# Gate check for export
def get_unconfirmed_sections(filing) -> list[str]:
    sections = [
        ("salary", filing.salary),
        ("interest", filing.interest_income),
        ("capgains", filing.capital_gains),
        # ...
    ]
    return [
        name for name, model in sections
        if model.status not in (SectionStatus.NONE, SectionStatus.CONFIRMED_AI, SectionStatus.CONFIRMED_USER)
    ]
```

**3F. What this replaces**

| Old | New |
|-----|-----|
| `section_confirmations: dict[str, SectionConfirmation]` | `status` field on each sub-model |
| `SectionConfirmation` with `judgements: list[FieldJudgement]` | Status enum — agent writes summary in tool response, not stored per-field |
| `personal_info.confirmed_sections: list[str]` | `personal_info.status` |
| `get_unconfirmed_sections()` + `get_unconfirmed_personal_sections()` | One method: check `.status` on each sub-model |
| `unconfirm_section(section)` | Set `sub_model.status = UNCONFIRMED` |
| `user_overridden_sections: list[str]` | Not needed — no auto-assembly |
| `CONFIRMABLE_SECTIONS` tuple | Derived from sub-models that have status field |
| `get_non_zero_fields_for_section()` | Still useful for agent to know what to verify |

**3G. FieldJudgement — keep or drop?**

Current `FieldJudgement` requires the agent to produce a verdict+source+note for EVERY non-zero field before confirming. This is heavy — agent makes 10+ tool calls per section.

Proposal: **drop per-field judgements for the status transition.** The agent's verification work is captured in the chat conversation (it reviewed the numbers with the user). The status enum captures the outcome. If we need audit detail later, store the agent's summary string on the section:

```python
class SalaryIncome(BaseModel):
    status: SectionStatus = SectionStatus.NONE
    status_note: str = ""  # "Verified against Form 16. HRA recalculated."
    status_at: str = ""    # ISO timestamp of last status change
    # ... fields ...
```

This cuts the confirm flow from "prepare N FieldJudgement objects" to "set status + optional note". Much simpler for both agent and UI quick-confirm.

**3H. Two-layer validation design**

Validation splits cleanly into two layers: model-level (Pydantic) and filing-level (business logic).

**Layer 1 — Pydantic model constraints (on the sub-models)**

Field-level validation that fires automatically at write time. No separate validator call needed — bad data is rejected before it's persisted. Lives on the sub-model itself.

```python
class PersonalInfo(BaseModel):
    status: SectionStatus = SectionStatus.NONE
    pan: str = ""
    aadhaar: str = ""
    pin_code: str = ""
    email: str = ""

    @field_validator("pan")
    @classmethod
    def _pan_format(cls, v):
        if v and not re.match(r"^[A-Z]{5}[0-9]{4}[A-Z]$", v):
            raise ValueError("PAN format: ABCDE1234F")
        return v.upper() if v else v

    @field_validator("aadhaar")
    @classmethod
    def _aadhaar_digits(cls, v):
        digits = re.sub(r"[^0-9]", "", v) if v else ""
        if digits and len(digits) != 12:
            raise ValueError("Aadhaar must be 12 digits")
        return digits

    @field_validator("pin_code")
    @classmethod
    def _pin_format(cls, v):
        if v and not re.match(r"^\d{6}$", v):
            raise ValueError("PIN code must be 6 digits")
        return v

    @field_validator("email")
    @classmethod
    def _email_format(cls, v):
        if v and not re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", v):
            raise ValueError("Invalid email format")
        return v

class SalaryIncome(BaseModel):
    status: SectionStatus = SectionStatus.NONE
    gross_salary: float = Field(default=0, ge=0)
    standard_deduction: float = Field(default=0, ge=0, le=75000)
    professional_tax: float = Field(default=0, ge=0, le=2500)
    tds_deducted: float = Field(default=0, ge=0)
    # ...

class Deductions(BaseModel):
    status: SectionStatus = SectionStatus.NONE
    nps_additional: float = Field(default=0, ge=0, le=50000)
    self_premium: float = Field(default=0, ge=0)
    parents_premium: float = Field(default=0, ge=0)
    # ...

    @computed_field
    @property
    def sec_80c_total(self) -> float:
        raw = (self.epf_contribution + self.ppf_contribution + self.elss_investment
               + self.life_insurance + self.nsc + self.tuition_fees
               + self.home_loan_principal + self.sukanya_samriddhi + self.tax_saver_fd)
        return min(150000, raw)
```

What goes here: non-negative constraints (`ge=0`), statutory caps (`le=75000`), format validation (PAN, Aadhaar, IFSC, email, PIN), computed fields with built-in caps (80C total capped at 1.5L).

What does NOT go here: anything that needs cross-section context.

**Layer 2 — Filing-level validation (business logic on full filing)**

Lives in `validate/validator.py`. Called explicitly before compute and export. Needs the full `TaxFiling` to cross-reference sections.

Three categories:

*Deduplication checks:*
```python
- employer_salaries: no two entries with same employer_tan
- AIS interest vs bank cert: same FD shouldn't appear in both sources
- multiple form16 docs with same TAN in source data → warn
```

*Cross-section consistency:*
```python
- salary.tds_deducted ≈ taxes_paid.tds_salary (within ₹1 tolerance)
- sum(employer_salaries) = salary aggregate (gross, TDS, etc.)
- AIS reported income vs filing income → "AIS says FD interest ₹38K, filing has ₹0"
- TDS credits in filing vs what government has (AIS TDS entries)
```

*Tax rule / completeness checks:*
```python
- ITR form eligibility (income ≤ 50L for ITR-1, no cap gains beyond limit)
- at least one income source has data
- all non-NONE sections are CONFIRMED_AI or CONFIRMED_USER (export gate)
- personal_info has PAN + address + bank (export gate)
- deductions claimed under new regime that won't apply → warning
- advance tax > 1.5x liability → warning (likely refund)
```

This replaces the current `_validate_personal_info`, `_validate_income`, `_validate_itr_form_eligibility`, `_validate_computation`, `_validate_deductions` functions in `validator.py` — same checks, but model-level validation (PAN format, field ranges) is now handled by Pydantic so the validator only does what needs full-filing context.

The CBDT JSON schema validation (Layer 2 of current system — `validate_itr_json`) and business rules (`cbdt_rules_itr1.py`) remain as-is — they validate the generated ITR JSON, not the filing. Separate concern, runs after ITR builder.

**What this means for `tax_update_section` service call:**

```python
def update_section(user_id, ay, section, fields):
    filing = get_tax_filing(user_id, ay)
    sub_model = _get_sub_model(filing, section)
    for field, value in fields.items():
        setattr(sub_model, field, value)
        # Pydantic field_validator fires here — rejects bad PAN, negative salary, etc.
        # If validation fails, ValueError propagates to MCP tool → agent gets error message
    sub_model.status = SectionStatus.UNCONFIRMED
    save_tax_filing(filing)
```

No explicit validation call needed at write time. Pydantic does it. Filing-level validation runs at compute/export time.

**3H. Computation results — separate from filing**

```python
class ComputeResult(BaseModel):
    """Output of computation — returned, not stored on filing."""
    old_regime: TaxComputation
    new_regime: TaxComputation
    recommended_regime: TaxRegime
    savings: float
    reason: str
    itr_form: ITRForm
    issues: list[Issue]

class ExportResult(BaseModel):
    """Output of ITR generation — returned, not stored on filing."""
    itr_form: str
    itr_json: dict
    warnings: list[str]
```

Filing stores input. Computation is a pure function of input + slab config. No stale derived data.

Only `filing.status` changes: `"draft"` → `"computed"` → `"exported"` (to track lifecycle, not store results).

**Files changed:** `models/tax.py` (major rewrite), `service.py`, `contracts.py`, `tax_server.py`, `gate.py`, `api/tax.py`
**Models deleted:** `SectionConfirmation`, `FieldJudgement`, `VALID_VERDICTS`, `VALID_SOURCES`
**New models:** `SectionStatus` enum, `TaxesPaid` sub-model

---

### Phase 4: Flatten package structure

**Goal:** Remove all shims and wrapper packages.

**4A. Delete shims**
- `tax/reconciler.py` → update `api/tax.py:28` to import from `tax.reconcile`
- `tax/regime_optimizer.py` → update `api/tax.py:28` to import from `tax.optimize`
- `tax/assembler.py` → already deleted in Phase 1

**4B. Flatten single-file packages**
- `tax/reconcile/__init__.py` (105 lines) → `tax/reconcile.py`
- `tax/optimize/__init__.py` (83 lines) → `tax/optimize.py`
- `tax/compute_engine/gate.py` (69 lines) → `tax/gate.py`, delete `compute_engine/`

**4C. Separate builders from engine**
- `engine/itr1_builder.py` → `tax/builders/itr1.py`
- `engine/itr2_builder.py` → `tax/builders/itr2.py`
- Delete `tax/output/` (was just re-exporting)
- `engine/` keeps only: calculator.py, old_regime.py, new_regime.py, common.py

**4D. Merge schema.py into contracts.py**
- Move `describe_schema()`, `describe_section()`, `_EDIT_GUIDE`, `_LAYERS` into contracts.py
- Delete `schema.py`

**Target structure:**
```
tax/
├── service.py            # shared backend surface
├── contracts.py          # boundary validation + schema description
├── reconcile.py          # advisory checks (was package, now file)
├── optimize.py           # regime comparison (was package, now file)
├── gate.py               # confirmed-data gate (was compute_engine/)
├── engine/
│   ├── calculator.py     # dispatch
│   ├── old_regime.py     # math
│   ├── new_regime.py     # math
│   └── common.py         # shared math
├── builders/
│   ├── itr1.py           # ITR-1 JSON (was engine/itr1_builder.py)
│   └── itr2.py           # ITR-2 JSON (was engine/itr2_builder.py)
├── validate/
│   ├── validator.py
│   ├── cbdt_rules_itr1.py
│   ├── cbdt_rules_itr2.py
│   └── result.py
└── data/
    └── *.json
```

**Files deleted:** 3 shims, `compute_engine/` package, `output/` package, `schema.py`
**Files moved:** 4 files relocated, ~15 import sites updated

---

### Phase 5: Clean up MCP + API surfaces

**Goal:** One MCP server, simple tool returns, thin API layer.

**5A. Kill `tax_tools.py` — consolidate to `tax_server.py` (:8766)**

- Move `tax_parse_document` → `tax_server.py` (calls connectors, saves RawExtraction)
- Move `tax_check_deductions` → `tax_server.py` (create `service.check_deductions()`)
- Delete `tax_tools.py` (1681 lines)
- Remove `from finagent.mcp_server.tools import tax_tools` from `server.py:31`
- Add `:8766` to `arth`/`arth-test` agent configs

**5B. Remove `{agent_summary, ui_data, ui_component}` envelope**

- MCP tools return plain data dicts
- UI refreshes via REST polling on `[DONE]` SSE event
- Clean up `chat.py` event translator

**5C. Clean up `api/tax.py`**

After Phase 1-4, most inline helpers are gone. Remaining endpoints become thin adapters over `service.py`. Target: ~500 lines down from 1100.

---

## Execution Order — Full Checklist

### Sprint 1: Stop the bleeding (fixes salary doubling, unblocks agent)

- [ ] **1.1** Remove auto-assembly from upload — delete `_apply_form16_to_filing()` call at `api/tax.py:100-101` and the helper at line 1049-1084 (Phase 1C)
- [ ] **1.2** Remove auto-assembly from compute — delete `assemble()` call at `service.py:179-185` (Phase 1E)
- [ ] **1.3** Make salary/TDS editable by agent — change `_EDIT_GUIDE` in `schema.py:47-50` from `tool: None` to `tax_update_field` (Phase 2A)
- [ ] **1.4** Verify salary doubling bug is fixed — test: upload Form 16 via UI, compute, check salary is not doubled

### Sprint 2: Model redesign (SectionStatus + clean TaxFiling)

- [ ] **2.1** Define `SectionStatus` enum: `none`, `unconfirmed`, `confirmed_ai`, `confirmed_user` (Phase 3B)
- [ ] **2.2** Add `status: SectionStatus`, `status_note: str`, `status_at: str` to every sub-model: `SalaryIncome`, `InterestIncome`, `CapitalGains`, `DividendIncome`, `WinningsIncome`, `OtherIncome`, `CryptoIncome`, `FreelanceIncome`, `HouseProperty`, `Deductions`, `PersonalInfo` (Phase 3C)
- [ ] **2.3** Create `TaxesPaid` sub-model (tds_salary, tds_non_salary, tcs, advance_tax, self_assessment) with status — extract from top-level TaxFiling fields (Phase 3C)
- [ ] **2.4** Add Pydantic field validators on sub-models: `ge=0` on amounts, `le=75000` on standard_deduction, `le=2500` on professional_tax, PAN/Aadhaar/IFSC/email format, `le=50000` on NPS 80CCD(1B), computed `sec_80c_total` capped at 1.5L (Phase 3H Layer 1)
- [ ] **2.5** Remove from TaxFiling: `old_regime`, `new_regime`, `recommended_regime`, `savings_from_recommendation`, `itr_form`, `itr_json`, `validation_errors`, `validation_warnings` — these become return values of compute/export (Phase 3I)
- [ ] **2.6** Remove from TaxFiling: `section_confirmations` dict, `user_overridden_sections` list — replaced by `status` on sub-models (Phase 3F)
- [ ] **2.7** Delete models: `SectionConfirmation`, `FieldJudgement`, `VALID_VERDICTS`, `VALID_SOURCES`, `CONFIRMABLE_SECTIONS` (Phase 3F)
- [ ] **2.8** Remove `PersonalInfo.confirmed_sections: list[str]` — replaced by `PersonalInfo.status` (Phase 3F)
- [ ] **2.9** Rewrite `service.update_field()` → set field value + set `sub_model.status = UNCONFIRMED` (Phase 3E)
- [ ] **2.10** Rewrite `service.confirm_section()` → set `sub_model.status = CONFIRMED_AI` or `CONFIRMED_USER` + `status_note` + `status_at` (Phase 3E)
- [ ] **2.11** Rewrite `get_unconfirmed_sections()` → single method, checks `.status` on each sub-model (Phase 3E)
- [ ] **2.12** Update `gate.py` `confirmed_view()` → use new status checks instead of `section_confirmations` dict (Phase 3E)
- [ ] **2.13** Update `optimize/__init__.py` `compare_regimes()` → return `ComputeResult` instead of mutating filing (Phase 3I)
- [ ] **2.14** Update `service.compute_filing()` → return `ComputeResult`, only set `filing.status = "computed"` (Phase 3I)
- [ ] **2.15** Update `service.generate_itr()` → return `ExportResult`, only set `filing.status = "exported"` (Phase 3I)
- [ ] **2.16** Update filing-level validator (`validate/validator.py`) — remove PAN/format/range checks (now on models), keep: dedup checks, cross-section consistency, tax rule checks, completeness gate (Phase 3H Layer 2)
- [ ] **2.17** Update `api/tax.py` endpoints to handle new model shape (no more `filing.old_regime`, use returned `ComputeResult`) 
- [ ] **2.18** Update `tax_server.py` MCP tools to handle new model shape
- [ ] **2.19** Update `contracts.py` — remove `FieldUpdate`, `SectionConfirmInput`, `FieldJudgementInput`. Add `SectionUpdate(section, fields)` contract
- [ ] **2.20** DB migration — existing filings in DB have old shape. Add version field or handle both shapes in `_deserialize_filing` during transition
- [ ] **2.21** Update all tests touching `section_confirmations`, `FieldJudgement`, `old_regime`/`new_regime` on filing

### Sprint 3: RawExtraction + clean upload path

- [ ] **3.1** Define `RawExtraction` Pydantic models in `models/extraction.py`: `ExtractedEmployer`, `ExtractedAIS`, `ExtractedBankInterest`, `ExtractedCapitalGains`, `ExtractedGenericDoc`, wrapper `RawExtraction` (Phase 1A)
- [ ] **3.2** Update `Form16Connector` to return `ExtractedEmployer` (Pydantic, not dataclass) (Phase 1B)
- [ ] **3.3** Update `AISConnector` to return `ExtractedAIS` (Phase 1B)
- [ ] **3.4** Update `BankInterestConnector` to return `ExtractedBankInterest` (Phase 1B)
- [ ] **3.5** Update any other connectors (capital gains, generic) (Phase 1B)
- [ ] **3.6** Update `api/tax.py` upload handler — store `RawExtraction.model_dump()` as `extraction_json`, consistent shape for all paths (Phase 1C)
- [ ] **3.7** Document deduplication — `save_tax_document` upserts on (user_id, ay, doc_type, employer_tan or filename) instead of always inserting (Phase 1D)
- [ ] **3.8** Delete `tax/io/__init__.py` — `assemble()`, `apply_form16()`, `_aggregate_salary()` (Phase 1F)
- [ ] **3.9** Delete `tax/assembler.py` shim (Phase 1F)
- [ ] **3.10** Update `tax_get_source_data` MCP tool — return typed extractions, support `section` filter param (Phase 2A)
- [ ] **3.11** Remove `_serialize()` in `api/tax.py` for tax docs — `model_dump()` handles it (Phase 1C)

### Sprint 4: Unified MCP tools + Verify flow

- [ ] **4.1** Implement `tax_update_section(section, fields)` MCP tool on `tax_server.py` — replaces `tax_update_field`, `tax_update_filing`, `tax_update_personal_info` (Phase 2A)
- [ ] **4.2** Implement `service.update_section(user_id, ay, section, fields)` — routes to sub-model, coerces types, sets status to UNCONFIRMED (Phase 2A)
- [ ] **4.3** Simplify `tax_confirm_section` MCP tool — takes `section`, `level` (ai/user), `note`. No more per-field judgements (Phase 2B)
- [ ] **4.4** Update `tax_get_schema` — return section status (none/unconfirmed/confirmed_ai/confirmed_user) alongside fields and values (Phase 2A)
- [ ] **4.5** Remove `_EDIT_GUIDE` dict from `schema.py` — every section is editable via same tool, no per-section routing needed (Phase 2A)
- [ ] **4.6** Add Verify button to `tax.html` — sends pre-built prompt to agent, opens chat sidebar, shows section-by-section progress (Phase 2C)
- [ ] **4.7** Write agent steering docs for verification workflow — read source data → fill sections → cross-check → confirm → report (Phase 2C)
- [ ] **4.8** Remove old `tax_update_field` tool from `tax_server.py` — replaced by `tax_update_section` (Phase 2A)
- [ ] **4.9** Move `tax_check_deductions` to `tax_server.py` — create `service.check_deductions()` (Phase 5A partial)
- [ ] **4.10** Move `tax_parse_document` to `tax_server.py` — thin wrapper, saves `RawExtraction` only (Phase 5A partial)

### Sprint 5: Package cleanup + consolidation

- [ ] **5.1** Merge `schema.py` into `contracts.py` — move `describe_schema()`, `describe_section()` (Phase 4D)
- [ ] **5.2** Delete 3 shims: `reconciler.py`, `regime_optimizer.py`, `assembler.py` (already deleted). Update `api/tax.py:28` import (Phase 4A)
- [ ] **5.3** Flatten `reconcile/__init__.py` → `reconcile.py` (single file) (Phase 4B)
- [ ] **5.4** Flatten `optimize/__init__.py` → `optimize.py` (single file) (Phase 4B)
- [ ] **5.5** Promote `compute_engine/gate.py` → `tax/gate.py`, delete `compute_engine/` package (Phase 4B)
- [ ] **5.6** Move `engine/itr1_builder.py` → `builders/itr1.py` (Phase 4C)
- [ ] **5.7** Move `engine/itr2_builder.py` → `builders/itr2.py` (Phase 4C)
- [ ] **5.8** Delete `tax/output/` package (was re-exporting builders) (Phase 4C)
- [ ] **5.9** Remove `{agent_summary, ui_data, ui_component}` envelope from all MCP tool returns — tools return plain data (Phase 5B)
- [ ] **5.10** Clean up `chat.py` `_translate_acp_event` — remove `ui_component` extraction path (Phase 5B)
- [ ] **5.11** Kill `tax_tools.py` (1681 lines) — all tools now on `tax_server.py` (Phase 5A)
- [ ] **5.12** Remove `from finagent.mcp_server.tools import tax_tools` from `server.py:31` (Phase 5A)
- [ ] **5.13** Add `arth-tax-tools` (:8766) to `arth`/`arth-test` agent configs for tax tools (Phase 5A)
- [ ] **5.14** Clean up `api/tax.py` — remove dead helpers, make endpoints thin adapters over `service.py` (Phase 5C)
- [ ] **5.15** Update all import paths across codebase for moved/renamed files (~15 sites) (Phase 4)
- [ ] **5.16** Update all tests for new import paths and deleted modules

### Sprint 6: Validation + hardening

- [ ] **6.1** Implement ITR-2 CBDT validation rules in `validate/cbdt_rules_itr2.py` — currently a stub (known gap)
- [ ] **6.2** Extract shared ITR-1/ITR-2 validation rules into `validate/common.py` — salary arithmetic, deduction caps, tax computation checks
- [ ] **6.3** Add AIS cross-reference check in filing-level validator — compare AIS source data vs filing, flag missing income ("AIS says FD interest ₹38K, filing has ₹0")
- [ ] **6.4** Add employer dedup validation — no two `employer_salaries` entries with same TAN
- [ ] **6.5** Add TDS consistency check — `salary.tds_deducted` ≈ `taxes_paid.tds_salary`
- [ ] **6.6** Remove placeholder email from ITR builders (`itr1_builder.py:107`, `itr2_builder.py:155`) — read from `filing.personal_info.email`
- [ ] **6.7** End-to-end test: upload Form 16 + AIS → Verify with agent → Compute → Generate ITR-1 JSON → validate against CBDT schema
- [ ] **6.8** End-to-end test: upload Form 16 + broker P&L → Verify → Compute → Generate ITR-2 JSON

---

## Files to Delete (total)
- `src/finagent/mcp_server/tools/tax_tools.py` (1681 lines)
- `src/finagent/tax/io/__init__.py`
- `src/finagent/tax/assembler.py`
- `src/finagent/tax/reconciler.py`
- `src/finagent/tax/regime_optimizer.py`
- `src/finagent/tax/schema.py`
- `src/finagent/tax/compute_engine/` (entire package)
- `src/finagent/tax/output/` (entire package)

## New Files
- `src/finagent/models/extraction.py` — typed RawExtraction models
- `src/finagent/tax/builders/itr1.py` — moved from engine/
- `src/finagent/tax/builders/itr2.py` — moved from engine/
- `src/finagent/tax/gate.py` — promoted from compute_engine/
- `src/finagent/tax/reconcile.py` — flattened from package
- `src/finagent/tax/optimize.py` — flattened from package
- `src/finagent/tax/validate/common.py` — shared ITR-1/ITR-2 rules
