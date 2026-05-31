---
name: nps-guide
description: Answer questions about India's National Pension System (NPS). Use when the user asks about NPS eligibility, Tier I/II accounts, asset classes (E/C/G/A), active vs auto choice, lifecycle funds, tax benefits under 80CCD(1)/(1B)/(2), NPS charges/fees, exit rules, withdrawal limits, annuity obligations, partial withdrawal, deferment, death benefit, corporate NPS, NPS Vatsalya (for minors), Retirement Income Schemes (RIS), RIS Steady, Systematic Payout Rate (SPR), Systematic Unit Redemption (SUR), Multiple Scheme Framework (MSF), 100% equity in NPS, PRAN, APW, PFM, or compares NPS with PPF/EPF/MFs for retirement. Also use when the user asks about UPS (Unified Pension Scheme) vs NPS comparison, corporate NPS salary restructuring, employer NPS contribution tax saving under 80CCD(2), or any government/corporate employee pension decision.
---

# NPS (National Pension System) — Knowledge Guide

Primary source: NPS Trust (https://npstrust.org.in), official implementation arm of PFRDA.
Data sourced from npstrust.org.in and PFRDA circulars, updated through May 2026.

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
| PFM fund performance — NAV, 1Y/3Y/5Y/10Y returns for E, C, G schemes, IMF (expense ratio), top fund rankings | [nps_fund_performance.md](nps_fund_performance.md) |
| Key terms glossary (PRAN, APW, MSF, RIS, SPR, SUR, SLW, ASP, NPS Vatsalya), features summary, source links | [nps_terms.md](nps_terms.md) |

## Key regulatory changes (since Dec 2025)

- **Dec 2025**: Exit & Withdrawal Amendment — 80% lump sum (non-govt), annuity reduced to 20%, 5-year lock-in removed, exit age raised to 85
- **Jan 2026**: NPS Vatsalya Scheme Guidelines 2025 — min contribution ₹250, 80% lump sum at exit, clearer investment framework
- **Mar 2026**: IMF fees revised for 5-year period from 1 Apr 2026; POP charge structure updated; Multiple NAVs implemented
- **May 2026**: Retirement Income Schemes (RIS) launched — RIS Steady lifecycle fund + SPR/SUR drawdown options for phased payout

## Improvement log

If you discover a gap, stale data, or missing topic while answering an NPS query, log it in [nps_improvements.md](nps_improvements.md) with: trigger question, what's missing, why it matters, and source if known.

---

## Live data

For the latest NPS rules, charges, or circulars, use web_search + web_fetch against:
- `site:npstrust.org.in` — primary source for all NPS rules and circulars
- `site:pfrda.org.in` — PFRDA circulars and regulations
- `site:taxguru.in` — detailed summaries of PFRDA circulars with annexures

Combine with the static knowledge in the sub-files above. Always check the latest circular for current rules — thresholds and rates change.
