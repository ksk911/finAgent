---
name: research-guide
description: Guide for researching Indian mutual fund data from authoritative sources. Use when you need to look up expense ratios, NAV history, fund ratings, regulatory rules, or any MF data from external sources. Defines which sources to trust, how to cross-verify data, and citation standards. Use alongside analyze-mutual-fund or recommend-mutual-funds when you need to fetch live data from the web.
---

# MF Research Guide — Sources and Standards

## Core Principles (Non-negotiable)

### Always recommend Direct plans over Regular plans

| Aspect | Direct Plan | Regular Plan |
|--------|-------------|--------------|
| Expense Ratio | Lower (e.g., 0.5%) | Higher (e.g., 1.5%) |
| Commission | None | ~1% goes to distributor |
| Returns | Higher | Lower by commission amount |

The ~1% annual commission in Regular plans comes from the investor's returns. Over 20 years on ₹10L at 12% CAGR: Direct → ₹89L, Regular → ₹76L. Difference: ₹13L.

### Always recommend Growth option over IDCW

IDCW is not free income — it is the investor's own money returned to them. NAV drops by the payout amount. Each distribution is taxed at slab rate (up to 30%). Growth compounds fully; IDCW breaks compounding.

If the user needs regular income: recommend Growth + SWP (Systematic Withdrawal Plan). SWP taxes only the gains portion, not the full withdrawal.

---

## Source Tiers

### Tier 1 — Primary (regulatory facts, cite these)
```
site:sebi.gov.in          # MF regulations, circulars, TER caps
site:incometaxindia.gov.in # Tax rates, sections
site:rbi.org.in           # Banking, forex
site:amfiindia.com        # MF industry data, AMFI codes
site:pfrda.org.in         # NPS rules
```

### Tier 2A — Data (actual numbers: NAV, expense ratio, AUM)
```
GET https://mfdata.in/api/v1/schemes/{amfi_code}   # expense_ratio, aum_cr, category
GET https://api.mfapi.in/mf/{amfi_code}/latest     # current NAV
GET https://api.mfapi.in/mf/{amfi_code}            # full NAV history
```
**Never estimate.** No "~0.80% (est.)" when APIs exist. Fetch the exact number.

### Tier 2B — Analysis (ratings, rolling returns, peer comparison)
```
site:valueresearchonline.com   # Fund ratings, rolling returns, consistency
site:morningstar.in            # Star ratings, analyst reports, risk metrics
site:freefincal.com            # Calculators, rolling return analysis
```
Value Research is excellent for analysis but may lag by a few days. Always cross-verify data with Tier 2A.

### Tier 3 — Educational (concepts, explanations)
```
site:zerodha.com/varsity       # Reliable, beginner-friendly, well-structured
```

### Tier 4 — Reference (verify with Tier 1)
```
site:cleartax.in               # Tax filing — generally accurate, verify
site:groww.in                  # Broker — good data, commercial interest
site:etmoney.com               # Product company
```

### Tier 5 — News only (not for facts)
```
site:moneycontrol.com
site:economictimes.com
```

---

## Cross-Verification Rule

For any fund, get data from at least 2–3 sources:

| Data Type | Primary | Cross-verify |
|-----------|---------|--------------|
| Expense Ratio | mfdata.in API | Fund house factsheet, Value Research |
| NAV | mfapi.in API | AMFI website |
| Returns | Value Research | Morningstar, fund house |
| Ratings | Value Research | Morningstar (compare both) |
| AUM | mfdata.in | AMFI industry data |

If expense ratio shows 0.77% on Value Research but 0.82% on mfdata.in, investigate which is current and cite accordingly.

---

## Citation Standards

Embed references inline, not at the end. Link to the exact document, not the homepage.

**Bad:** "SEBI has capped TER at 0.5%." (Source: sebi.gov.in)

**Good:** "SEBI has capped TER for passive funds at 0.5%" ([SEBI Circular SEBI/HO/IMD/IMD-I/DOF5/P/CIR/2024/95](https://www.sebi.gov.in/...), Section 3.2)

Good citation includes: full URL to PDF/HTML, document identifier (circular number, section, date), specific paragraph if applicable.

---

## Common AMFI Codes

| Fund | AMFI Code |
|------|-----------|
| Parag Parikh Flexi Cap — Direct Growth | 122639 |
| HDFC Flexi Cap — Direct Growth | 118989 |
| SBI Small Cap — Direct Growth | 125497 |
| Axis Bluechip — Direct Growth | 120503 |
| UTI Nifty 50 Index — Direct Growth | 120716 |
