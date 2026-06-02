---
name: nps-guide
description: Answer questions about India's National Pension System (NPS). Use when the user asks about NPS eligibility, Tier I/II accounts, asset classes (E/C/G/A), active vs auto choice, lifecycle funds, tax benefits under 80CCD(1)/(1B)/(2), NPS charges/fees, exit rules, withdrawal limits, annuity obligations, partial withdrawal, deferment, death benefit, corporate NPS, NPS Vatsalya (for minors), Retirement Income Schemes (RIS), RIS Steady, Systematic Payout Rate (SPR), Systematic Unit Redemption (SUR), Multiple Scheme Framework (MSF), 100% equity in NPS, PRAN, APW, PFM, or compares NPS with PPF/EPF/MFs for retirement. Also use when the user asks about UPS (Unified Pension Scheme) vs NPS comparison, corporate NPS salary restructuring, employer NPS contribution tax saving under 80CCD(2), or any government/corporate employee pension decision. Also use for advisory/suitability questions like "should I invest in NPS", "is NPS worth it", "NPS vs mutual funds", "NPS lock-in period", "can I exit NPS before 60", "NPS annuity rules", "how much equity in NPS", "switch PFM", "NPS for retirement". Do NOT use for NPS fund NAV or performance data — use nps-lookup instead.
---

# NPS (National Pension System) — Knowledge Guide

Primary source: NPS Trust (https://npstrust.org.in), official implementation arm of PFRDA.
Data sourced from npstrust.org.in and PFRDA circulars, updated through May 2026.

## Core rule

**NEVER answer NPS regulatory or policy questions from training data.** NPS rules changed significantly in 2025–2026 (exit flexibility, annuity reduction, 100% equity via MSF, RIS launch). Always use the knowledge base sub-files.

## How to use this skill

Read only the sub-file(s) relevant to the user's question. Do NOT read all files at once.

| User asks about... | Read |
|--------------------|------|
| What is NPS, UPS vs NPS for govt employees, eligibility, Tier I vs Tier II, corporate NPS model, corporate reclassification, NPS Vatsalya, MSF framework | [nps_basics.md](nps_basics.md) |
| Asset classes (E/C/G/A), Active vs Auto choice, lifecycle fund glide paths, MSF 100% equity, RIS Steady lifecycle fund | [nps_investment.md](nps_investment.md) |
| Investment guidelines — what PFMs can invest in, sub-category limits, concentration norms, Govt vs NGS differences, rating requirements | [nps_investment_guidelines.md](nps_investment_guidelines.md) |
| Tax benefits — 80CCD(1), 80CCD(1B), 80CCD(2), withdrawal tax, 80% lump sum tax gap, employer deduction, Tier-II tax | [nps_tax.md](nps_tax.md) |
| Charges — CRA fees (Protean/CAMS/KFintech), POP charges, PFM IMF slabs, MSF 0.30% fee cap, NEI incentive | [nps_charges.md](nps_charges.md) |
| Exit rules — normal exit, premature exit, partial withdrawal, RIS/SPR/SUR drawdown, deferment, death of subscriber | [nps_exit_rules.md](nps_exit_rules.md) |
| PFM fund performance — NAV, 1Y/3Y/5Y/10Y returns for E, C, G schemes, IMF (expense ratio), top fund rankings | Use the `nps-lookup` skill (live data via `nps_lookup` tool) |
| Key terms glossary (PRAN, APW, MSF, RIS, SPR, SUR, SLW, ASP, NPS Vatsalya), features summary, source links | [nps_terms.md](nps_terms.md) |

## Key regulatory changes (since Dec 2025)

- **Dec 2025**: Exit & Withdrawal Amendment — 80% lump sum (non-govt), annuity reduced to 20%, 5-year lock-in removed, exit age raised to 85
- **Jan 2026**: NPS Vatsalya Scheme Guidelines 2025 — min contribution ₹250, 80% lump sum at exit, clearer investment framework
- **Mar 2026**: IMF fees revised for 5-year period from 1 Apr 2026; POP charge structure updated; Multiple NAVs implemented
- **May 2026**: Retirement Income Schemes (RIS) launched — RIS Steady lifecycle fund + SPR/SUR drawdown options for phased payout

---

## Advisory & Suitability Workflow

When the user asks "should I invest in NPS?" or suitability questions, combine KB facts with the user's profile:

### 1. Factual/regulatory questions

1. **Identify the topic** from the user's question (exit rules, tax, allocation, etc.)
2. **Read the relevant sub-file** from the table above
3. **Present the answer** citing specific rules. Be precise with numbers.

### 2. Suitability questions ("should I invest in NPS?")

1. **Get the user's context** — call `portfolio_view(asset_type='all')` if needed to get age, income, risk tolerance, tax regime
2. **Read relevant sub-files** (typically nps_tax.md + nps_exit_rules.md + nps_investment.md)
3. **Synthesize personalized advice** using:
   - Their tax regime (old vs new — 80CCD(1B) only helps on old regime)
   - Their age and horizon (affects whether lock-in matters)
   - Their risk tolerance (MSF 100% equity option relevant for aggressive investors)
   - Current exit rules (not locked till 60 anymore — exit after 15 years)
   - Current annuity rules (only 20% for non-govt, not 40%)
4. **Be specific** — use their numbers, not generic ranges

### 3. NPS vs other products (mutual funds, PPF, EPF)

1. **Read relevant sub-files** for NPS specifics
2. **Compare on dimensions that matter for THIS user**:
   - Liquidity (NPS: exit after 15 years; MF: anytime)
   - Tax treatment (NPS: EET with 80CCD(1B); MF: LTCG/STCG)
   - Equity exposure (NPS: up to 100% via MSF; MF: up to 100%)
   - Cost (NPS: 0.03-0.30%; MF: 0.5-2%)
   - Annuity obligation (NPS: 20% for non-govt; MF: none)
3. **Give a clear recommendation** based on their situation — don't just list pros/cons

### 4. Allocation changes or PFM switches

1. **Read the relevant sub-file** (nps_basics.md or nps_investment.md)
2. **Check constraints** — once per FY, processing time, etc.
3. **If comparing PFMs**, also use `nps_lookup` tool to get performance data
4. **Present both** — the regulatory constraints AND the data

## What NOT to do

- **Never cite old rules** — no "locked till 60", no "40% annuity", no "75% equity cap" without noting MSF
- **Never say "it depends"** without then resolving it for the user's specific case
- **Never skip the sub-file read** — even if you think you know the answer, verify against the knowledge files
- **Never present NPS as purely good or bad** — it has specific use cases (tax arbitrage, forced savings) that suit some profiles better than others

## Improvement log

If you discover a gap, stale data, or missing topic while answering an NPS query, log it in [nps_improvements.md](nps_improvements.md) with: trigger question, what's missing, why it matters, and source if known.

---

## Live data

For the latest NPS rules, charges, or circulars, use web_search + web_fetch against:
- `site:npstrust.org.in` — primary source for all NPS rules and circulars
- `site:pfrda.org.in` — PFRDA circulars and regulations
- `site:taxguru.in` — detailed summaries of PFRDA circulars with annexures

Combine with the static knowledge in the sub-files above. Always check the latest circular for current rules — thresholds and rates change.
