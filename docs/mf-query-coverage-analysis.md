# MF Query Coverage Analysis

Tracking whether our current skills and tools can handle real user queries from the knowledge repo.

## Skills available
1. `analyze-mutual-fund` — single fund lookup, comparison (X vs Y), suitability check
2. `recommend-mutual-funds` — category-level fund suggestions
3. `review-portfolio` — portfolio health check (diversification, overlap, cost)

## Tools available
- `mf_search` — search/filter/sort funds by name, category, metrics
- `mf_analyze` — performance, risk, stress, SIP simulation for a fund
- `portfolio_view` — user's stored holdings
- `profile_collect` — gather user profile data
- `goal_manage` — financial goals

---

## Topic: mf-fund-selection

### Query types found

| # | Query type | Example | Handled by | Gap? |
|---|---|---|---|---|
| 1 | "Suggest a fund in category X" | "Please suggest large cap MF" / "Suggest small cap" | `recommend-mutual-funds` | ✅ No gap |
| 2 | "Is fund X good?" / "Reviews on X fund" | "Is this mutual fund sahi hai?" / "Reviews on HDFC silver ETF FoF" | `analyze-mutual-fund` | ✅ No gap |
| 3 | "Allocate ₹X across funds" | "30000 monthly mutual fund investment — allocate" / "₹20k SIP split" | ❌ None | 🔴 **GAP: No skill for allocation/portfolio construction** |
| 4 | "Should I exit/switch fund X?" | "Should I exit Nippon 500 momentum?" / "What should I do with this fund?" | `analyze-mutual-fund` (suitability check) | 🟡 Partial — can evaluate the fund but lacks exit-timing logic (exit load, LTCG, market cycle) |
| 5 | "X vs Y — which is better?" | "HDFC flexi vs SBI banking" / "Which Nippon cap to switch to?" | `analyze-mutual-fund` (comparison) | ✅ No gap |
| 6 | "Invest lumpsum of ₹X for Y years" | "9L for 5 years" / "2L lumpsum for 2 years" | ❌ None | 🔴 **GAP: No lumpsum allocation guidance (differs from SIP — horizon-risk mapping matters more)** |
| 7 | "Is now a good time to invest in X?" | "Is RN a good time for silver?" / "Which fund in this dip?" | ❌ None | 🟡 **GAP: Market timing questions — agent should deflect but educate on time-in-market** |
| 8 | "Is 2 funds enough?" / "Can I stick to just 2 MFs?" | "Only HDFC flexi + Nippon multiasset — enough?" | `review-portfolio` (fund count check) | 🟡 Partial — works if holdings stored, but user is asking hypothetically about a *planned* portfolio |
| 9 | "Review my funds" (listed in chat, not stored) | "Tell me how good these are — PPFAS, HDFC flexi, Kotak midcap, Nippon index" | `analyze-mutual-fund` (multi-fund) | 🟡 Partial — can analyze each, but no single-call portfolio review for non-stored holdings |
| 10 | "Rebalance without capital gains" | "How to rebalance without withdrawing?" | ❌ None | 🟡 **GAP: Procedural/educational — not a tools question, needs knowledge about SWP/STP/fresh SIP rebalancing** |
| 11 | "Move MF to equity / direct stocks" | "Transfer mutual funds to equity" | ❌ None | 🟡 **Out of scope — stocks are not MF** |
| 12 | "Multi-asset fund selection" | "Which multi-asset fund for SIP?" | `recommend-mutual-funds` | ✅ No gap (category = multi-asset) |
| 13 | "Sector/thematic fund opinion" | "What's your opinion on banking sector?" | `analyze-mutual-fund` + web_search | 🟡 Partial — can analyze fund, but sector outlook needs web search and is opinion-heavy |

### Summary for mf-fund-selection

| Status | Count | Key gaps |
|--------|-------|----------|
| ✅ Fully handled | 4 | Category suggest, fund analysis, comparison, multi-asset |
| 🟡 Partially handled | 6 | Exit timing, hypothetical portfolio review, rebalancing mechanics, sector outlook, planned allocation validation |
| 🔴 Not handled | 3 | **SIP allocation from scratch**, **lumpsum allocation**, **market timing education** |

### Top priority gap: Portfolio construction / SIP allocation skill
The most common query pattern is "I have ₹X/month, help me build a portfolio." This needs:
- Profile awareness (age, risk, horizon)
- Category allocation logic (large/mid/small/flexi/debt split)
- Fund count guidance (₹3k = 1 fund, ₹15k = 3-4 funds, ₹50k+ = diversified)
- Index vs active guidance
- This is NOT the same as `recommend-mutual-funds` (which serves one category at a time)

---

## Topic: mf-over-diversification-overlap

### Query types found

| # | Query type | Example | Handled by | Gap? |
|---|---|---|---|---|
| 1 | "Is my portfolio over-diversified?" / "Too many funds?" | "Is it really a problem having 10+ MFs?" / "Have too many funds, help consolidate" | `review-portfolio` (fund count check) | ✅ No gap — skill has fund count diagnostic |
| 2 | "Do my funds overlap?" / "How much overlap is too much?" | "Will overlapping create problem in long run?" / "Overlap between Nifty 50 and PPFAS — problem?" | `review-portfolio` (overlap check) | 🟡 **Partial — skill flags same-category duplication but cannot compute actual stock-level overlap %** (tools don't expose underlying holdings) |
| 3 | "Is it OK to have 2 funds in same category?" | "Having two funds of each category — any cons?" / "Is it a good idea to invest in 2 small cap funds?" | `review-portfolio` | 🟡 Partial — can flag but needs nuanced reasoning (same AMC vs different, overlap %, category size) |
| 4 | "Should I consolidate X and Y?" | "Should I consolidate PPFC and UTI Nifty 50?" / "Which Quant fund to keep?" | `analyze-mutual-fund` (comparison) | ✅ Can compare and recommend which to keep |
| 5 | "Is 1-2 funds enough?" / "One fund portfolio — is it enough?" | "How foolish is it to invest all in 1 MF?" / "Do I need more than 2 funds?" | ❌ None specific | 🟡 **Partial — review-portfolio handles "too many" but not "too few" well. Needs minimum diversification guidance.** |
| 6 | "What's the right number of funds?" | "One fund enough or max two?" / "What is the ideal number?" | `review-portfolio` (fund count ranges) | ✅ Skill has 4-8 as sweet spot guidance |
| 7 | "Multiple funds same AMC — is that a risk?" / "AMC concentration" | "Should I keep only one Quant fund?" / "All Quant funds overlap" | `review-portfolio` (AMC concentration check) | ✅ Skill checks AMC concentration |
| 8 | "How to measure overlap objectively?" | "How do you objectively measure MF portfolio diversification and overlap?" | ❌ None | 🔴 **GAP: No tool exposes stock-level holdings for overlap computation** |
| 9 | "Max amount in a single fund before concentration risk?" | "What is the rough amount for concentration risk in one fund?" | ❌ None | 🟡 Partial — review-portfolio doesn't have absolute ₹ thresholds, only % allocation |
| 10 | "How to consolidate without tax hit?" | "What to do with too many MFs?" / "Rebalance without capital gains" | ❌ None | 🟡 **GAP: Exit strategy with tax implications (LTCG grandfathering, exit load timing)** |
| 11 | "Goals-based investing and overlap" | "In goal-based investing, how to avoid overlap across different goals?" | ❌ None | 🟡 **GAP: Multi-goal portfolio construction where same funds serve different goals** |
| 12 | "Index + active — is overlap OK?" | "PPFC + Nifty 50 index — 35% overlap, should I worry?" | `review-portfolio` + `analyze-mutual-fund` | 🟡 Partial — can identify overlap exists, but needs to explain *why* index+active overlap is often acceptable |
| 13 | "What if AMC underperforms benchmark — what to do?" | "What to do when specific AMC underperforms?" | `analyze-mutual-fund` (performance check) | 🟡 Partial — can show underperformance but lacks "when to exit an underperformer" framework |

### Summary for mf-over-diversification-overlap

| Status | Count | Key gaps |
|--------|-------|----------|
| ✅ Fully handled | 4 | Over-diversification flag, consolidation comparison, fund count guidance, AMC concentration |
| 🟡 Partially handled | 7 | Stock-level overlap %, "too few" guidance, tax-aware exit, goal-based overlap, index+active overlap reasoning, underperformance exit rules |
| 🔴 Not handled | 2 | **Stock-level overlap computation** (tool limitation), **tax-aware consolidation strategy** |

### Key insight
The `review-portfolio` skill handles this topic reasonably well at the *structural* level (category duplication, fund count, AMC concentration). The main **tool limitation** is that `mf_search` and `mf_analyze` don't expose underlying stock holdings, so actual overlap % cannot be computed. The skill can flag *likely* overlap (same category = likely overlap) but can't prove it with numbers.

The **tax-aware exit/consolidation** gap is cross-cutting — it applies here, in mf-fund-selection, and likely in mf-portfolio-cleanup too.

---

## Topic: mf-portfolio-cleanup

*(To be analyzed next)*

---
