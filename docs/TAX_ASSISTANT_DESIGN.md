# Arth Tax Assistant — Design Plan (Through Phase 3b)

> **Goal:** Extend Arth from portfolio advisor → digital CA for salaried Indians.
> Covers AY 2026-27 (FY 2025-26) filing under Income Tax Act, 1961.
>
> Last updated: June 2026

---

## Executive Summary

### The Real Workflow (What People Actually Do)

Every salaried Indian's tax filing looks like this:

```
1. Collect documents:
   - Form 16 (from employer)
   - Bank interest certificates (savings + FD)
   - Mutual fund capital gains statement (from CAMS/KFintech/broker)
   - Stock trading P&L statement (from Zerodha/Groww/Angel)
   - Rent receipts, home loan statement, donation receipts
   - Any other income proof

2. Send everything to CA on WhatsApp/email

3. CA asks clarifying questions:
   - "Did you switch jobs?" / "Old or new regime?"
   - "Any property sold?" / "Foreign income?"

4. CA computes, fills ITR, sends back for review

5. User says "looks good" → CA files on portal
```

**Arth replaces steps 2-4.** The user dumps documents (same as they'd send to CA),
Arth extracts everything, asks clarifying questions via chat, reconciles across
documents, computes both regimes, and produces the ITR JSON ready for portal upload.

**The CA costs ₹2-5K per filing. Arth does it for free. Same input, same output.**

### End State (Phase 3b)

User uploads their document bundle → Arth parses all of them → cross-references
and reconciles (catches mismatches) → asks clarifying questions if needed →
computes optimal regime → generates ITR-1/ITR-2 JSON → user downloads and
uploads to incometax.gov.in with Aadhaar OTP.

---

## Landscape: What Exists & What We Can Leverage

### Open Source Projects

| Project | What It Does | Stack | License | Leverage Opportunity |
|---------|-------------|-------|---------|---------------------|
| **[Form16x](https://github.com/ri-sh/Form16x)** | Form 16 PDF parser → structured JSON | Python (camelot-py, pdfplumber) | MIT | **HIGH** — Drop-in Form 16 connector |
| **[casparser](https://github.com/codereverser/casparser)** | MF CAS statement parser (already in Arth) | Python | MIT | Already integrated — CAS data |

### Commercial APIs (Pay-per-call)

| Provider | What It Does | Pricing | Use Case |
|----------|-------------|---------|----------|
| **[Sandbox (Quicko)](https://developer.sandbox.co.in/docs/income-tax)** | Capital gains calc, Form 16 extraction, P&L reports | Paid (per-call) | Fallback for complex cap gains; Form 16 OCR for scanned docs |
| **[DeepVue](https://docs.deepvue.ai/reference/itr/introduction)** | ITR download, 26AS/AIS retrieval via user consent | Paid | Future: auto-import AIS data with user auth |
| **[SurePass](https://surepass.io/income-tax-return/)** | ITR verification API | Paid | Post-filing verification |

### Government Portal (incometax.gov.in)

- **ITR offline utility**: Excel/JSON format. User fills offline → generates JSON → uploads.
- **ITR JSON schema**: The portal accepts a specific JSON structure per form type. The schema
  changes yearly (AY-specific). We reverse-engineer the schema from the offline utility.
- **Pre-filled JSON**: Users can download pre-filled data from the portal (contains AIS data).
  Arth could parse this as an input source.
- **No public API for submission**: Filing requires user interaction (Aadhaar OTP / DSC).
  Arth generates the JSON; user handles the upload + verification step.

---

## The Document Bundle: What Arth Ingests

| Document | What It Contains | How User Gets It | Parser |
|----------|-----------------|------------------|--------|
| **Form 16** | Salary breakup, TDS, employer details, deductions claimed | Employer (HR portal) | Form16x (MIT) |
| **Bank interest certificate** | Savings account + FD/RD interest earned | Bank (net banking download) | PDF/text parser (custom) |
| **MF capital gains statement** | Fund-wise STCG/LTCG, purchase/sale dates, cost basis | CAMS/KFintech/Groww | casparser CG report OR custom |
| **Stock P&L statement** | Trade-wise gains, STT paid, turnover | Zerodha Console / Groww / Angel | Broker-specific parser |
| **Rent receipts** | Monthly rent paid, landlord PAN (if >₹1L/yr) | Self (or landlord) | Simple form / OCR |
| **Home loan certificate** | Interest + principal paid, lender details | Bank (annual statement) | PDF parser |
| **Donation receipts (80G)** | Amount, donee PAN, 50%/100% category | NGO/institution | OCR / manual |
| **AIS (Annual Info Statement)** | All income the IT dept already knows about | incometax.gov.in download | JSON (structured) or PDF |

**Not all documents are mandatory.** Arth should work with whatever subset the user provides, fill what it can, and ask for what's missing.

---

## Integration Strategy: Form16x as Connector

Form16x (MIT) is a mature Form 16 PDF parser with:

- Part A extraction (employer/employee details, quarterly TDS, challan info)
- Part B extraction (salary breakup, exemptions, Chapter VI-A deductions)
- Multi-employer consolidation (job-switch scenarios)
- Tax calculation with old/new regime comparison
- ~85-90% field coverage on digital PDFs
- Confidence scores per extracted field

**Integration:**
- Add as a pip dependency (`form16x`)
- Build `finagent/connectors/form16.py` implementing our `Connector` ABC
- Maps Form16x output → our `TaxProfile` + `SalaryIncome` domain models
- Falls back to Sandbox API for scanned/OCR-heavy PDFs

```python
# Connector integration sketch
class Form16Connector(Connector):
    def detect(self, file_path: Path) -> bool:
        # Check if PDF contains Form 16 markers
        ...

    def parse(self, file_path: Path, password: str = "") -> list[SalaryIncome]:
        from form16x import EnhancedForm16Extractor
        extractor = EnhancedForm16Extractor()
        result = extractor.extract_all(tables)
        return [self._map_to_domain_model(result)]

    def target_domain(self) -> str:
        return "tax"
```

---

## Data Model

### New Domain Models (`finagent/models/tax.py`)

```python
from dataclasses import dataclass, field
from enum import Enum


class TaxRegime(Enum):
    OLD = "old"
    NEW = "new"


class ITRForm(Enum):
    ITR1 = "ITR-1"  # Salary + 1 house property + other sources (< ₹50L)
    ITR2 = "ITR-2"  # Salary + capital gains + multiple properties + foreign


@dataclass
class SalaryIncome:
    """Extracted from Form 16 Part B."""
    employer_name: str = ""
    employer_tan: str = ""
    assessment_year: str = ""
    gross_salary: float = 0           # Section 17(1)
    perquisites: float = 0            # Section 17(2)
    profits_in_lieu: float = 0        # Section 17(3)
    
    # Exemptions under Section 10
    hra_exemption: float = 0
    lta_exemption: float = 0
    other_exemptions: float = 0
    
    # Section 16 deductions
    standard_deduction: float = 50000  # ₹75K from FY 2024-25 under new regime
    professional_tax: float = 0
    entertainment_allowance: float = 0
    
    # TDS
    tds_deducted: float = 0
    tds_deposited: float = 0


@dataclass
class CapitalGains:
    """Computed from MF transactions + other asset sales."""
    # Equity (MF + Stocks) — LTCG above ₹1.25L taxed at 12.5%
    equity_stcg: float = 0            # Short-term (< 12 months) @ 20%
    equity_ltcg: float = 0            # Long-term (≥ 12 months) @ 12.5%
    equity_ltcg_exempt: float = 0     # First ₹1.25L exempt
    
    # Debt MF — taxed at slab rate
    debt_stcg: float = 0
    debt_ltcg: float = 0
    
    # Property
    property_stcg: float = 0
    property_ltcg: float = 0
    
    # Grandfathering (for pre-2018 equity)
    grandfathered_amount: float = 0
    
    # Transaction details for Schedule 112A
    equity_transactions: list[dict] = field(default_factory=list)
```

```python
@dataclass
class OtherIncome:
    """Interest, dividends, rental, etc."""
    savings_interest: float = 0       # 80TTA deduction up to ₹10K
    fd_interest: float = 0
    rd_interest: float = 0
    dividend_income: float = 0        # Taxable from FY 2020-21
    rental_income: float = 0
    rental_municipal_tax: float = 0
    other_sources: float = 0


@dataclass
class Deductions:
    """Chapter VI-A deductions (applicable under old regime)."""
    # Section 80C (max ₹1.5L)
    epf_contribution: float = 0
    ppf_contribution: float = 0
    elss_investment: float = 0
    life_insurance: float = 0
    nsc: float = 0
    tuition_fees: float = 0
    home_loan_principal: float = 0
    sukanya_samriddhi: float = 0
    tax_saver_fd: float = 0
    sec_80c_total: float = 0          # Capped at ₹1.5L
    
    # Section 80CCD(1B) — NPS additional (max ₹50K)
    nps_additional: float = 0
    
    # Section 80D — Medical insurance
    self_premium: float = 0           # Max ₹25K (₹50K if senior)
    parents_premium: float = 0        # Max ₹25K (₹50K if senior parent)
    preventive_health: float = 0      # Max ₹5K (within 80D limit)
    
    # Section 80E — Education loan interest (no limit)
    education_loan_interest: float = 0
    
    # Section 80G — Donations
    donations_100_pct: float = 0      # PM Relief etc
    donations_50_pct: float = 0       # Other eligible
    
    # Section 80TTA/80TTB
    savings_interest_deduction: float = 0  # Max ₹10K (₹50K for seniors)
    
    # Section 24(b) — Home loan interest
    home_loan_interest: float = 0     # Max ₹2L for self-occupied


@dataclass 
class TaxComputation:
    """Result of tax computation for one regime."""
    regime: TaxRegime
    gross_total_income: float = 0
    total_deductions: float = 0
    taxable_income: float = 0
    tax_on_income: float = 0
    surcharge: float = 0
    cess: float = 0                   # 4% Health & Education cess
    total_tax_liability: float = 0
    tds_already_paid: float = 0
    advance_tax_paid: float = 0
    self_assessment_tax: float = 0
    tax_refund_or_payable: float = 0  # Negative = refund
    effective_tax_rate: float = 0
    rebate_87a: float = 0             # Up to ₹25K (new) / ₹12.5K (old)
```

```python
@dataclass
class TaxFiling:
    """Complete tax filing for a user for one assessment year."""
    user_id: int
    assessment_year: str              # "2026-27"
    financial_year: str               # "2025-26"
    itr_form: ITRForm = ITRForm.ITR1
    status: str = "draft"             # draft | computed | validated | exported
    
    # Income sources
    salary: SalaryIncome = field(default_factory=SalaryIncome)
    capital_gains: CapitalGains = field(default_factory=CapitalGains)
    other_income: OtherIncome = field(default_factory=OtherIncome)
    deductions: Deductions = field(default_factory=Deductions)
    
    # Computation results (both regimes computed, user picks or we recommend)
    old_regime: TaxComputation | None = None
    new_regime: TaxComputation | None = None
    recommended_regime: TaxRegime | None = None
    savings_from_recommendation: float = 0
    
    # Output
    itr_json: dict | None = None      # The JSON blob for portal upload
    validation_errors: list[str] = field(default_factory=list)
    validation_warnings: list[str] = field(default_factory=list)

    def determine_itr_form(self) -> ITRForm:
        """Auto-detect which ITR form is needed."""
        needs_itr2 = (
            self.capital_gains.equity_stcg > 0 or
            self.capital_gains.equity_ltcg > 0 or
            self.capital_gains.property_ltcg > 0 or
            self.salary.gross_salary > 5000000 or  # > ₹50L
            len(self.capital_gains.equity_transactions) > 0
        )
        return ITRForm.ITR2 if needs_itr2 else ITRForm.ITR1
```

---

## Architecture: Arth as Digital CA

The mental model: **user dumps documents → Arth acts like a CA** — extracts, reconciles,
asks questions, computes, and produces the filing.

### The CA Workflow, Automated

```
┌─────────────────────────────────────────────────────────────────────┐
│  STEP 1: DOCUMENT INTAKE                                             │
│                                                                       │
│  User uploads whatever they have (same as emailing their CA):         │
│  Form 16, bank certificates, MF CG statement, stock P&L, receipts    │
│                                                                       │
│  Arth auto-detects document type, routes to appropriate parser.       │
│  Missing docs? Arth asks: "I don't see your bank interest cert.       │
│  Do you have FD income this year?"                                    │
└───────────────────────────┬─────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────────────┐
│  STEP 2: EXTRACT & RECONCILE (what a CA does mentally)               │
│                                                                       │
│  • Parse each document into structured data                           │
│  • Cross-reference: Does Form 16 TDS match bank's TDS certificate?    │
│  • Cross-reference: Does MF CG statement match AIS data?             │
│  • Flag discrepancies: "Your Form 16 shows ₹1.8L TDS but AIS shows   │
│    ₹1.95L — you likely have FD TDS of ₹15K not reflected."           │
│  • Ask clarifying questions: "Did you sell any property this year?"    │
│    "Are you claiming HRA? What's your monthly rent?"                  │
└───────────────────────────┬─────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────────────┐
│  STEP 3: COMPUTE & OPTIMIZE (what you pay the CA for)                │
│                                                                       │
│  • Assemble all income sources into one picture                       │
│  • Apply all eligible deductions (auto-detect from documents)         │
│  • Compute tax under both regimes                                     │
│  • Recommend the regime that saves more (with clear reasoning)        │
│  • Flag missed deductions: "You paid ₹45K health premium but          │
│    only claimed ₹25K in Form 16 — want to claim the balance?"        │
└───────────────────────────┬─────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────────────┐
│  STEP 4: GENERATE & REVIEW (the deliverable)                         │
│                                                                       │
│  • Select correct ITR form (ITR-1 or ITR-2)                           │
│  • Build the ITR JSON matching incometax.gov.in schema                │
│  • Show pre-filing summary (like CA sends a filled form for review)   │
│  • Run validation (same checks the portal would run)                  │
│  • User reviews → downloads JSON → uploads to portal                  │
└─────────────────────────────────────────────────────────────────────┘
```

### What Makes This Better Than a CA

| Aspect | Human CA | Arth |
|--------|----------|------|
| Cost | ₹2-5K per filing | Free |
| Turnaround | 3-7 days (during peak: 2+ weeks) | Minutes |
| Errors | CAs make errors too (wrong regime, missed deductions) | Deterministic computation, validated against schema |
| Transparency | "Trust me, I calculated it" | Every number traceable to source document |
| Availability | 9-5, overloaded in July | Always available |
| Cross-reference | Manual, error-prone | Automated document reconciliation |

### What a CA Still Does Better (Our Limitations)

- Judgment on grey areas (clubbing of income, HUF structuring, DTAA)
- Handling notices and disputes
- Business income (ITR-3/4) — we explicitly don't support this initially
- NRI taxation with complex DTAA scenarios

These are Phase 4+ or "consult a CA" recommendations.

---

## Architecture: Where Tax Plugs In

### New Modules

```
src/finagent/
├── tax/                          # NEW: Tax domain
│   ├── __init__.py
│   ├── agent.py                  # TaxAgent (DomainAgent subclass)
│   ├── assembler.py              # Merges all data sources → TaxFiling
│   ├── capital_gains.py          # Computes CG from MF transactions
│   ├── regime_optimizer.py       # Recommends old vs new with reasoning
│   ├── engine/                   # Tax computation + ITR JSON builders
│   │   ├── __init__.py
│   │   ├── calculator.py        # Slab computation logic (old + new regime)
│   │   ├── itr1_builder.py      # ITR-1 JSON builder (from CBDT schema)
│   │   ├── itr2_builder.py      # ITR-2 JSON builder (from CBDT schema)
│   │   ├── validator.py         # Rule-based validation
│   │   └── schemas/             # CBDT JSON schemas per AY
│   └── data/
│       ├── tax_slabs_2026.json   # AY 2026-27 slab rates
│       └── section_limits.json   # Deduction limits by section
│
├── connectors/
│   ├── form16.py                 # NEW: Form 16 PDF → SalaryIncome
│   └── ais.py                    # NEW: AIS/TIS PDF/JSON → OtherIncome
│
├── models/
│   └── tax.py                    # NEW: All tax dataclasses above
│
├── storage/
│   └── tax_ops.py                # NEW: CRUD for tax filings
│
├── api/
│   └── tax.py                    # NEW: /tax/* endpoints
│
└── mcp_server/tools/
    └── tax_tools.py              # NEW: MCP tools for agent
```

### Routing Integration

The intent classifier gets a new domain:

```python
# In orchestrator/engine.py — add to intent routes
"tax" → TaxAgent
# Subtypes: estimate, regime_compare, deduction_check, file_itr, capital_gains
```

### Data Flow

```
┌─────────────────────────────────────────────────────────────────┐
│                    DATA SOURCES                                   │
├─────────────┬──────────────┬─────────────┬─────────────────────┤
│  Form 16    │  AIS/TIS     │  MF Holdings│  User Profile       │
│  (upload)   │  (upload)    │  (existing) │  (existing)         │
└──────┬──────┴──────┬───────┴──────┬──────┴──────┬──────────────┘
       │             │              │              │
       ▼             ▼              ▼              ▼
┌──────────────────────────────────────────────────────────────────┐
│                    TAX DATA ASSEMBLER                              │
│                                                                    │
│  1. Parse Form 16 → SalaryIncome                                  │
│  2. Parse AIS → OtherIncome (interest, dividends, property)       │
│  3. Compute capital gains from MF transactions                     │
│  4. Pull deductions from profile (insurance, NPS, EPF, loans)      │
│  5. Assemble → TaxFiling                                           │
└───────────────────────────┬──────────────────────────────────────┘
                            │
                            ▼
┌──────────────────────────────────────────────────────────────────┐
│                    TAX ENGINE                                      │
│                                                                    │
│  • calculate_tax(old_regime) → TaxComputation                      │
│  • calculate_tax(new_regime) → TaxComputation                      │
│  • validate(TaxFiling) → errors/warnings                           │
│  • build_itr_json(TaxFiling) → JSON for portal upload              │
└───────────────────────────┬──────────────────────────────────────┘
                            │
                            ▼
┌──────────────────────────────────────────────────────────────────┐
│                    TAX AGENT (conversational)                      │
│                                                                    │
│  • "What's my tax liability?" → estimate                           │
│  • "Old or new regime?" → regime_compare with reasoning            │
│  • "Am I using all deductions?" → deduction_check                  │
│  • "Generate my ITR" → file_itr → downloadable JSON                │
│  • "How much cap gains tax?" → capital_gains breakdown             │
└──────────────────────────────────────────────────────────────────┘
```

---

## Phased Implementation Plan

### Phase 2.5 — Quick Tax Estimate (2-3 weeks)

**Goal:** Even before document uploads, give a rough estimate from existing Arth data.
This is the "hey CA, roughly how much will I owe?" phone call.

| Task | Details | Depends On |
|------|---------|-----------|
| `models/tax.py` | Core dataclasses (above) | Nothing |
| `tax/capital_gains.py` | Compute STCG/LTCG from MF transaction history already in DB | `models/tax.py` |
| `tax/assembler.py` (basic) | Pull salary from profile, deductions from assets, CG from holdings | `capital_gains.py` |
| `tax/regime_optimizer.py` | Compare old vs new regime, return recommendation + ₹ savings | `assembler.py` |
| Tax estimation MCP tool | `estimate_tax` tool for the agent | `regime_optimizer.py` |
| Agent skill | `agent/arth/skills/tax-estimator/SKILL.md` | Tool ready |

**What the user sees:**
```
User: "How much tax will I owe this year?"
Arth: "Based on your profile (₹18L salary, ₹45K insurance, NPS ₹50K)
       and MF capital gains (₹32K LTCG from redemptions this FY):
       
       Old Regime: ₹2,34,000 tax (after 80C: ₹1.5L, 80D: ₹45K, 80CCD: ₹50K)
       New Regime: ₹2,52,000 tax (standard deduction ₹75K only)
       
       ✅ Old regime saves you ₹18,000.
       
       This is a rough estimate. For exact filing, upload your Form 16 and
       bank interest certificates and I'll do the full computation."
```

**No new uploads needed** — works purely from existing profile + holdings data.

---

### Phase 3a — Document Intake + Full Computation (4-6 weeks)

**Goal:** User dumps their document bundle (same as they'd send to CA). Arth parses
everything, cross-references, asks clarifying questions, and shows complete tax picture.

**The core experience:**
```
User: [uploads Form 16 PDF, bank interest cert, MF CG statement]

Arth: "Got it. Here's what I've extracted:

       📄 Form 16 (Tech Corp India Pvt Ltd)
       • Gross salary: ₹18,00,000
       • TDS deducted: ₹1,80,000
       • 80C claimed: ₹1,50,000 (EPF ₹96K + PPF ₹54K)
       
       📄 Bank Interest Certificate (HDFC Bank)
       • Savings interest: ₹12,400
       • FD interest: ₹38,000
       • TDS on FD: ₹3,800
       
       📄 MF Capital Gains (CAMS)
       • LTCG: ₹42,000 (3 funds redeemed)
       • STCG: ₹8,200 (1 switch)
       
       ⚠️ A few questions:
       1. I see ₹38K FD interest but only ₹3,800 TDS. Want me to 
          account for the full interest as income?
       2. Do you pay rent? (HRA exemption could save you ₹40-80K)
       3. Any health insurance premium beyond what's in Form 16?
       
       Once you clarify, I'll compute both regimes."
```

| Task | Details | Depends On |
|------|---------|-----------|
| **Document parsers** | | |
| `connectors/form16.py` | Form16x integration. `Connector` ABC. | form16x pip install |
| `connectors/bank_interest.py` | Parse bank interest certificates (common PDF formats) | pdfplumber |
| `connectors/mf_capital_gains.py` | Parse CAMS/KFintech CG statement PDF | casparser CG or custom |
| `connectors/stock_pnl.py` | Parse Zerodha/Groww/Angel P&L statements | Custom per broker |
| `connectors/ais.py` | Parse AIS JSON download from portal | JSON parser |
| **Upload & extraction** | | |
| Document upload UI | Drag-and-drop zone, multi-file. Auto-detect type. | Connectors |
| Auto-detection | Identify document type from content (Form 16, bank cert, etc.) | All parsers |
| Extraction status | Show what was extracted per document + confidence | Parsers |
| **Reconciliation (the CA brain)** | | |
| `tax/reconciler.py` | Cross-reference all documents, find mismatches | All parsers |
| Clarifying questions | LLM-powered follow-ups based on gaps/mismatches | Reconciler |
| Missing document detection | "I notice MF gains but no CG statement — want to upload?" | Reconciler |
| **Computation** | | |
| Tax computation engine | Build `finagent/tax/engine/calculator.py` from slab config | Slab config |
| `tax/assembler.py` (full) | Merge all parsed docs + clarifications → TaxFiling | Everything above |
| Regime comparison + recommendation | Side-by-side with clear reasoning | Engine |
| Deduction optimizer | "You could save ₹12K more with NPS ₹50K contribution" | Assembler |
| **Storage & API** | | |
| `storage/tax_ops.py` | Persist TaxFiling, uploaded docs, extraction results per AY | Models |
| `api/tax.py` | `POST /tax/upload`, `GET /tax/summary`, `GET /tax/regime` | All above |

**Key reconciliation logic (what makes this CA-quality):**

```python
class TaxReconciler:
    """Cross-references all uploaded documents. Flags issues like a CA would."""
    
    def reconcile(self, filing: TaxFiling) -> list[Issue]:
        issues = []
        
        # TDS mismatch: Form 16 vs AIS
        if filing.ais and filing.salary:
            if abs(filing.ais.tds_salary - filing.salary.tds_deducted) > 100:
                issues.append(Issue(
                    type="mismatch",
                    severity="warning",
                    message=f"Form 16 shows TDS ₹{filing.salary.tds_deducted:,.0f} "
                            f"but AIS shows ₹{filing.ais.tds_salary:,.0f}. "
                            f"You may have TDS from other sources."
                ))
        
        # Missing income: AIS shows interest not in bank cert
        if filing.ais and filing.ais.interest_income > (
            filing.other_income.savings_interest + filing.other_income.fd_interest
        ):
            issues.append(Issue(
                type="missing_income",
                severity="error",
                message="AIS reports more interest income than your bank certificates. "
                        "Upload remaining bank certificates to avoid notice."
            ))
        
        # Deduction gap: 80C not maxed
        if filing.deductions.sec_80c_total < 150000:
            gap = 150000 - filing.deductions.sec_80c_total
            issues.append(Issue(
                type="optimization",
                severity="info",
                message=f"You have ₹{gap:,.0f} room under 80C. "
                        f"EPF/PPF/ELSS could save you ₹{gap * 0.3:,.0f} in tax."
            ))
        
        # HRA not claimed but salary shows HRA component
        # Job switch: multiple Form 16s
        # Capital gains without corresponding transactions
        ...
        
        return issues
```

---

### Phase 3b — ITR JSON Generation (3-4 weeks)

**Goal:** Generate the exact JSON file that uploads to incometax.gov.in. This is the
"CA sends you the filled form for review" step.

**The core experience:**
```
User: "I've uploaded everything. Generate my ITR."

Arth: "Here's your filing summary for AY 2026-27:

       📋 ITR-2 (because you have capital gains)
       
       Income:
       • Salary (net): ₹15,20,000
       • Capital Gains (LTCG): ₹42,000 | (STCG): ₹8,200
       • Other Sources: ₹50,400 (FD ₹38K + Savings ₹12.4K)
       • Gross Total: ₹16,20,600
       
       Deductions (Old Regime):
       • 80C: ₹1,50,000 | 80D: ₹45,000 | 80CCD(1B): ₹50,000
       • 80TTA: ₹10,000 | Total: ₹2,55,000
       
       Tax Computation:
       • Old Regime: ₹2,18,400 (recommended ✅)
       • New Regime: ₹2,41,200
       • You save: ₹22,800 with Old Regime
       
       TDS already paid: ₹1,83,800
       Balance payable: ₹34,600 (self-assessment tax)
       
       ✅ Validation passed (0 errors, 0 warnings)
       
       [Download ITR-2 JSON] [View detailed breakdown]
       
       Next: Upload this JSON to incometax.gov.in → 
       e-File → Income Tax Returns → Upload JSON → Verify with Aadhaar OTP"
```

| Task | Details | Depends On |
|------|---------|-----------|
| ITR-1 JSON builder | Build from CBDT offline utility JSON schema | Phase 3a |
| ITR-2 JSON builder | Build from CBDT schema (capital gains schedules, 112A) | Phase 3a |
| Schedule 112A generator | Per-transaction LTCG listing (ISIN, buy/sell dates, gains) | `capital_gains.py` |
| Validation + error UX | Show validation errors in UI, let user fix before export | Builder |
| JSON download endpoint | `GET /tax/itr-json` → downloadable file | Builder |
| Pre-filing review UI | Summary page with all schedules, confirm before export | All above |
| Tax filing guide | Step-by-step instructions for uploading JSON to portal | Documentation |
| AIS mismatch detector | Flag differences between computed and AIS-reported values | `ais.py` |

**ITR form selection logic:**

```
ITR-1 (Sahaj) — eligible if ALL of:
  ✓ Total income ≤ ₹50L
  ✓ Income only from: salary, one house property, other sources (interest/dividend)
  ✓ No capital gains
  ✓ No foreign income/assets
  ✓ Agricultural income ≤ ₹5K

ITR-2 — needed if ANY of:
  ✗ Capital gains (MF redemptions, stock sales, property)
  ✗ Income > ₹50L
  ✗ Multiple house properties
  ✗ Foreign income or assets (ESOP in US company)
  ✗ Director in a company
```

Most Arth users with MF portfolios will need ITR-2 (because of capital gains from
redemptions or switches). This is why ITR-2 support is critical — not a "nice to have."

**JSON structure (ITR-1 example, from CBDT schema):**

```json
{
  "ITR": {
    "ITR1": {
      "CreationInfo": { "SWVersionNo": "1.0", "SWCreatedBy": "SW9999999" },
      "Form_ITR1": {
        "FormName": "ITR-1",
        "AssessmentYear": "2026-27",
        "SchemaVer": "Ver1.0"
      },
      "PersonalInfo": { ... },
      "FilingStatus": { ... },
      "ITR1_IncomeDeductions": {
        "GrossSalary": 1800000,
        "Salary": 1800000,
        "IncomeFromOtherSources": 45000,
        "GrossTotIncome": 1845000,
        "DeductionsUnderScheduleVIA": 245000,
        "TotalIncome": 1600000
      },
      "ITR1_TaxComputation": {
        "TotalTaxPayable": 234000,
        "TDS": { "TotalTDSSal": 180000 },
        "BalTaxPayable": 54000
      },
      "Schedule80G": { ... },
      "Verification": { ... }
    }
  }
}
```

---

## Agent Integration

### Conversational Flow (How Arth Behaves Like a CA)

The tax agent isn't just a computation tool — it's a **conversational CA replacement**.
It should behave the way a good CA does:

**1. Intake:** "Send me whatever you have, I'll figure it out."
**2. Extraction:** "Here's what I found in your documents."
**3. Clarification:** "A few questions before I compute..."
**4. Computation:** "Here's your tax under both regimes."
**5. Delivery:** "Here's your ITR ready to upload."

```
# Example multi-turn conversation:

User: "I need to file my taxes. Here are my documents."
      [uploads: Form16.pdf, HDFC_Interest_Cert.pdf, CAMS_CG_Statement.pdf]

Arth: "I've received 3 documents. Parsing them now...

       ✅ Form 16 — Tech Corp (FY 2025-26, TDS: ₹1.8L)
       ✅ Bank Interest — HDFC (Savings: ₹12.4K, FD: ₹38K)
       ✅ MF Capital Gains — CAMS (LTCG: ₹42K, STCG: ₹8.2K)
       
       A few questions:
       1. Do you have any other bank accounts with interest income?
       2. Are you paying rent? I see HRA in your salary but no claim.
       3. Did you make any NPS contributions beyond what's in Form 16?"

User: "Yes I pay 30K rent. No other bank accounts. 50K NPS."

Arth: "Got it. With ₹30K/month rent in [your city from profile], 
       your HRA exemption is ₹2,16,000.
       
       Adding NPS ₹50K under 80CCD(1B).
       
       Computing both regimes...
       
       Old Regime: ₹1,92,000 ← recommended (saves ₹38K)
       New Regime: ₹2,30,000
       
       Want me to generate the ITR JSON for filing?"

User: "Yes, go ahead."

Arth: "Generated ITR-2 JSON (you need ITR-2 because of capital gains).
       ✅ All validations passed.
       
       [Download ITR-2 JSON]
       
       To file:
       1. Go to incometax.gov.in → Login
       2. e-File → Income Tax Returns → File Now
       3. Select AY 2026-27, ITR-2, Upload JSON
       4. Upload the file I just generated
       5. Verify with Aadhaar OTP
       
       You'll need to pay ₹12,000 self-assessment tax before filing.
       I can help with the challan details if needed."
```

### MCP Tools (for agent/arth skills)

### MCP Tools (for agent/arth skills)

| Tool | Description | Phase |
|------|-------------|-------|
| `estimate_tax` | Quick tax estimate from existing profile + holdings | 2.5 |
| `compare_regimes` | Detailed old vs new breakdown with reasoning | 2.5 |
| `check_deductions` | Identify unused 80C/80D/80CCD space | 2.5 |
| `compute_capital_gains` | STCG/LTCG from MF transactions for the FY | 2.5 |
| `parse_form16` | Ingest Form 16 PDF, return structured salary data | 3a |
| `parse_ais` | Ingest AIS, return other income + TDS cross-check | 3a |
| `assemble_filing` | Build complete TaxFiling from all sources | 3a |
| `optimize_deductions` | Suggest investments to maximize deductions | 3a |
| `generate_itr_json` | Produce ITR-1/ITR-2 JSON for download | 3b |
| `validate_filing` | Run validation rules, return errors/warnings | 3b |
| `reconcile_ais` | Compare computed vs AIS-reported, flag mismatches | 3b |

### Agent Skill (`agent/arth/skills/tax-filing/SKILL.md`)

```yaml
---
name: tax-filing
description: >
  Help user estimate tax, compare regimes, identify deduction opportunities,
  and generate ITR JSON for filing. Handles Form 16 uploads, capital gains
  computation from MF transactions, and AIS reconciliation.
triggers:
  - tax filing
  - ITR
  - income tax
  - old regime new regime
  - capital gains tax
  - 80C 80D deductions
  - Form 16
  - tax return
---
```

### Steering Addition (`agent/arth/steering/tax-guidance.md`)

Key rules for the tax agent:
- Always compute both regimes and show the savings difference
- Never say "you should file ITR-X" without checking eligibility criteria
- Disclaimer: "This is a computation tool, not professional tax advice. Verify with a CA for complex cases."
- Flag when AIS shows income not reflected in Form 16 (common for FD interest, dividends)
- Capital gains: always distinguish between STCG and LTCG, show the ₹1.25L LTCG exemption
- For NRIs or foreign income: explicitly say "ITR-2 required, consult a CA for DTAA benefits"

---

## UI Design

### New Tab: "Tax" (alongside Overview, MF, Goals, Chat, Profile)

**Phase 2.5 — Estimation card (no uploads, just existing data):**
```
┌───────────────────────────────────────────────────┐
│  💡 Quick Tax Estimate (FY 2025-26)               │
├───────────────────────────────────────────────────┤
│  Based on your profile + MF holdings              │
│                                                   │
│  Old Regime: ₹2,34,000  │  New Regime: ₹2,52,000 │
│       ✅ saves ₹18K      │                        │
│                                                   │
│  ⚡ For exact filing, upload your documents below. │
└───────────────────────────────────────────────────┘
```

**Phase 3a/3b — Full document-based filing:**
```
┌───────────────────────────────────────────────────┐
│  📁 Tax Filing (AY 2026-27)      Status: Ready ✓  │
├───────────────────────────────────────────────────┤
│                                                   │
│  ┌─────────────────────────────────────────────┐  │
│  │  Drop your tax documents here               │  │
│  │  Form 16, bank certs, CG statements,        │  │
│  │  rent receipts — whatever you'd send to CA   │  │
│  │                                             │  │
│  │  [Browse Files]                             │  │
│  └─────────────────────────────────────────────┘  │
│                                                   │
│  📄 Uploaded Documents                             │
│  ├── ✅ Form 16 (Tech Corp) — salary ₹18L        │
│  ├── ✅ HDFC Interest Certificate — ₹50.4K       │
│  ├── ✅ CAMS CG Statement — LTCG ₹42K           │
│  └── ⚠️ Missing: Rent receipts (HRA claimable)   │
│                                                   │
│  💬 Clarifications needed (2)                      │
│  ├── Monthly rent amount? [₹30,000] [Skip]       │
│  └── NPS contribution? [₹50,000] [Skip]          │
│                                                   │
│  📊 Tax Summary                                    │
│  ┌────────────────────┬────────────────────┐      │
│  │  Old Regime        │  New Regime         │      │
│  │  ₹1,92,000 ✅      │  ₹2,30,000         │      │
│  │  TDS paid: ₹1,83K  │  TDS paid: ₹1,83K  │      │
│  │  Balance: ₹8,200   │  Balance: ₹47,000   │      │
│  └────────────────────┴────────────────────┘      │
│                                                   │
│  [Generate ITR JSON ↓]   [View full breakdown]    │
│                                                   │
│  ⓘ Filing instructions will appear after download │
└───────────────────────────────────────────────────┘
```

The UI should feel like a **document upload portal with a smart assistant**,
not a form-filling exercise. Users dump files → Arth does the work.

---

## Safety & Compliance

### Guardrails

1. **No direct filing** — Arth generates JSON; user uploads to portal and completes verification
   (Aadhaar OTP / DSC). This avoids needing CA authorization.

2. **Disclaimers** — Every tax output includes:
   > "This is a computation tool. Arth does not provide professional tax advice.
   > For complex cases (NRI, business income, legal disputes), consult a Chartered Accountant."

3. **Validation before export** — ITR JSON is only downloadable after passing all validation rules.
   Errors block download; warnings are shown but don't block.

4. **AIS reconciliation** — If AIS data contradicts user data, Arth flags it prominently.
   Under-reporting income is a compliance risk; Arth should never help hide income.

5. **Data sensitivity** — Form 16 contains PAN, salary, employer details. Same local-first
   principles apply. No data leaves the user's Arth instance. PDF is parsed locally.

6. **Year-specific logic** — Tax slabs, deduction limits, and ITR schemas change yearly.
   The engine must be versioned by AY. Config files (`tax_slabs_2026.json`) are swappable.

---

## Capital Gains: Leveraging Existing MF Data

Arth's biggest advantage over standalone tax tools: **it already has transaction-level MF data.**

CAS statements parsed by casparser include:
- Purchase date + units + NAV (cost basis)
- Redemption/switch date + units + NAV (sale price)
- ISIN codes (needed for Schedule 112A)

**Computation logic (`tax/capital_gains.py`):**

```python
def compute_mf_capital_gains(holdings: list[MFHolding], fy_start: date, fy_end: date):
    """Compute STCG/LTCG from MF transactions in the financial year."""
    stcg_total = 0
    ltcg_total = 0
    schedule_112a = []  # Per-scrip LTCG details

    for holding in holdings:
        for txn in holding.transactions:
            if txn.type not in ("REDEMPTION", "SWITCH_OUT"):
                continue
            if not (fy_start <= txn.date <= fy_end):
                continue
            
            # FIFO: match against purchase lots
            cost_basis = fifo_cost(holding.transactions, txn)
            gain = txn.amount - cost_basis
            holding_days = (txn.date - purchase_date).days

            is_equity = holding.category in EQUITY_CATEGORIES
            ltcg_threshold = 365 if is_equity else 1095  # 36 months for debt

            if holding_days >= ltcg_threshold:
                ltcg_total += gain
                if is_equity:
                    schedule_112a.append({
                        "isin": holding.isin,
                        "scheme_name": holding.scheme_name,
                        "units": txn.units,
                        "purchase_date": purchase_date,
                        "purchase_nav": purchase_nav,
                        "sale_date": txn.date,
                        "sale_nav": txn.nav,
                        "cost": cost_basis,
                        "sale_value": txn.amount,
                        "gain": gain
                    })
            else:
                stcg_total += gain

    # Apply ₹1.25L LTCG exemption for equity
    ltcg_exempt = min(ltcg_total, 125000)
    ltcg_taxable = max(ltcg_total - 125000, 0)

    return CapitalGains(
        equity_stcg=stcg_total,
        equity_ltcg=ltcg_total,
        equity_ltcg_exempt=ltcg_exempt,
        equity_transactions=schedule_112a
    )
```

This is a significant value-add. Most users struggle to compute capital gains correctly,
especially with SIP investments creating dozens of purchase lots per fund.

---

## Testing Strategy

| Test Type | What | How |
|-----------|------|-----|
| Unit — Tax slabs | Verify computation for edge cases (₹7L boundary, surcharge thresholds) | Pytest with known inputs/outputs |
| Unit — Capital gains | FIFO matching, STCG/LTCG classification, ₹1.25L exemption | Mock transactions |
| Unit — Regime comparison | Old vs new for various income + deduction combos | Parametrized tests |
| Integration — Form16x | Parse sample PDFs, verify extracted fields match expected | Real anonymized PDFs |
| Integration — ITR JSON | Generate JSON, validate against CBDT schema | Schema validation |
| E2E — Full flow | Upload Form 16 → compute → generate JSON → validate | Selenium/API tests |
| Cross-check — Known returns | Compare Arth's output against manually filed returns | Gold-standard dataset |

**Validation approach for ITR JSON:**
- Download the offline utility from incometax.gov.in
- Load our generated JSON into it
- It should pass all built-in validations without errors
- This is the definitive test — if the portal utility accepts it, it's correct

---

## Timeline & Milestones

| Week | Phase | Milestone | Ship to Beta? |
|------|-------|-----------|---------------|
| 1 | 2.5 | `models/tax.py` + `capital_gains.py` + unit tests | No |
| 2 | 2.5 | `assembler.py` (basic) + `regime_optimizer.py` + MCP tool | Yes — "how much tax?" works |
| 3 | 2.5 | Agent skill + steering + beta testing | Yes — estimation in chat |
| 4 | 3a | Form16x integration + `connectors/form16.py` | No |
| 5 | 3a | Bank interest cert parser + MF CG statement parser | No |
| 6 | 3a | Document upload UI + auto-detection + multi-file | Yes — upload & parse |
| 7 | 3a | `tax/reconciler.py` + clarifying questions via chat | Yes — CA-like Q&A |
| 8 | 3a | Tax computation engine + full regime comparison | Yes — full tax picture |
| 9 | 3a | Stock P&L parser + AIS connector + deduction optimizer | Yes — complete data |
| 10 | 3b | ITR-1 JSON builder + validation | Yes — simple filers can export |
| 11 | 3b | ITR-2 JSON builder + Schedule 112A (capital gains) | Yes — most users covered |
| 12 | 3b | Pre-filing review UI + filing instructions + edge cases | Yes — ready for real use |
| 13 | 3b | Validation against portal offline utility + QA + polish | Production-ready |

**Total: ~13 weeks (3 months)** from start to production-ready filing.

**Critical path:** Form 16 parser → Assembler → Engine → ITR JSON builder.
Broker P&L parsers and AIS can be added incrementally without blocking the core flow.

---

## Document Parsers: The Heavy Lifting

The quality of the filing depends entirely on extraction accuracy. Here's
the parser strategy per document type:

### Form 16 — `connectors/form16.py`

**Library:** Form16x (MIT, pip installable)
**Coverage:** ~85-90% on digital PDFs, lower on scanned
**Extracts:** Employer details, salary breakup (17(1)/(2)/(3)), exemptions (S.10),
deductions (S.16), Chapter VI-A, quarterly TDS, tax computation

**Edge cases to handle:**
- Multi-employer (job switch): Two Form 16s for one FY → consolidate
- Part A only (some companies issue separately): need Part B for full breakup
- Password-protected PDFs (many employers password-protect)
- Government Form 16 (different layout from private sector)

### Bank Interest Certificate — `connectors/bank_interest.py`

**Library:** Custom (pdfplumber + regex patterns)
**Challenge:** Every bank has a different format. No standard.
**Strategy:**
1. Template matching for top 5 banks (HDFC, SBI, ICICI, Axis, Kotak)
2. LLM fallback: send PDF text to Gemini Flash for structured extraction
3. Manual entry fallback: "I couldn't parse this — enter savings interest and FD interest"

**Extracts:** Savings interest, FD interest (per deposit), RD interest, TDS deducted

### MF Capital Gains Statement — `connectors/mf_capital_gains.py`

**Library:** casparser (already integrated) has beta CG report support.
**Alternative:** Parse CAMS/KFintech CG statement PDF directly.
**Extracts:** Per-fund STCG/LTCG, purchase date, sale date, cost basis, sale value, gain

**Bonus:** Arth already has MF transaction data from CAS uploads. Can compute CG
independently and cross-verify against the CG statement.

### Stock P&L Statement — `connectors/stock_pnl.py`

**Library:** Custom per broker (Zerodha, Groww, Angel have different formats)
**Challenge:** Zerodha Console exports a tradewise P&L as Excel/CSV. Others vary.
**Strategy:**
1. Zerodha CSV parser (largest broker, covers 40%+ of users)
2. Groww PDF parser
3. Generic: LLM extraction as fallback

**Extracts:** Equity STCG/LTCG, speculative gains, STT paid, turnover

### AIS (Annual Information Statement) — `connectors/ais.py`

**Library:** JSON parser (AIS downloadable as JSON from incometax.gov.in)
**Status:** Structured format — easiest to parse.
**Extracts:** ALL income the IT dept knows about (salary, interest, dividends, 
property sale, MF transactions, share transactions, foreign remittances)

**Key use:** Reconciliation source of truth. If AIS says it, the IT dept already knows.
Not reporting something in AIS is a guaranteed notice.

### Rent Receipts / Home Loan / Donations — Simple Input

These are less standardized. Strategy:
- Provide a simple form (amount + details) rather than PDF parsing
- Optional: receipt upload for record-keeping (store but don't parse)
- HRA: just need monthly rent + city (metro/non-metro)
- Home loan: principal + interest from bank statement
- Donations: amount + donee PAN + category (50%/100%)

---

## Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|-----------|
| ITR JSON schema changes yearly | JSON rejected by portal | Version schema by AY; update within 2 weeks of portal opening |
| Form16x accuracy drops on scanned PDFs | Bad data ingestion | Confidence scoring; flag low-confidence extractions; fallback to manual entry |
| New Income Tax Act 2025 changes rules | Computation logic wrong | Monitor CBDT notifications; the new act applies from TY 2026-27, our first target is AY 2026-27 (still old act) |
| Capital gains FIFO is complex | Wrong CG computation | Extensive unit tests; compare against casparser's beta CG report; let user override |
| User trust for tax filing | Users hesitate to use | Pre-filing review with every number visible; validation passing; "compare with your CA" messaging |

---

## Open Questions (To Resolve Before Building)

1. **ITR-2 builder**: We build both ITR-1 and ITR-2 ourselves from the CBDT offline utility schema.
   Most MF investors need ITR-2 for capital gains.

2. **Bank cert parsing**: Custom templates vs LLM extraction? **Recommendation: both** —
   template for top 5 banks, LLM fallback for others. Let user confirm extracted values.

4. **Storage of uploaded PDFs**: Do we keep the original files? **Recommendation: yes** (in
   user's local storage, not cloud). Needed for re-extraction if parser improves.

5. **Multi-year**: Should we support filing for previous years (belated/revised returns)?
   **Recommendation: AY 2026-27 first**, add previous years based on demand.

6. **Self-assessment tax challan**: Should Arth help generate the challan for balance payable?
   **Recommendation: yes, Phase 3b** — it's just a pre-filled link to the NSDL/Protean portal.

7. **Advance tax reminders**: For users with significant CG/other income, quarterly advance tax
   is due. **Recommendation: Phase 4** — it's a notification feature, not core filing.

---

## Why This Wins (Competitive Positioning)

```
                    Manual/CA          Software-Assisted     AI Agent
                   ┌──────────────┬───────────────────┬──────────────────┐
                   │              │                   │                  │
  Free             │  Self-file   │  IT Dept offline  │  Arth ← HERE    │
                   │  (painful)   │  utility (ugly)   │  (CA-quality,   │
                   │              │                   │   zero cost)     │
                   ├──────────────┼───────────────────┼──────────────────┤
                   │              │                   │                  │
  Paid             │  CA/Firm     │  ClearTax         │  EZTax AI       │
                   │  (₹2-5K)    │  Tax2Win          │  (paid)          │
                   │              │  (₹500-2K)        │                  │
                   │              │                   │                  │
                   └──────────────┴───────────────────┴──────────────────┘
```

**Arth's position:** AI-agent quality (like a CA) at zero cost (like self-filing).

**Key differentiators vs ClearTax/Tax2Win:**
- They make you fill forms. Arth parses your documents (same input you'd give a CA).
- They charge for capital gains computation. Arth computes it from data it already has.
- They don't cross-reference your documents. Arth reconciles like a CA would.
- They're form-filling tools. Arth is a conversational assistant that asks smart questions.

---

## References

- [Form16x GitHub](https://github.com/ri-sh/Form16x) — MIT, Form 16 PDF parser
- [Sandbox Income Tax API](https://developer.sandbox.co.in/docs/income-tax) — Commercial API for CG calc + Form 16 OCR
- [DeepVue ITR/AIS API](https://docs.deepvue.ai/reference/itr/introduction) — Commercial API for AIS retrieval
- [incometax.gov.in Offline Utility](https://www.incometax.gov.in/iec/foportal/downloads/income-tax-returns) — Official ITR forms + JSON schema
- [ClearTax ITR-2 Guide](https://cleartax.in/s/itr2) — Reference for ITR-2 eligibility and structure
