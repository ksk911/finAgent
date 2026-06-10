---
name: review-portfolio
description: Run a structured health check on the user's mutual fund portfolio. Use when the user asks "is my portfolio diversified?", "review my portfolio", "any overlap in my funds?", "should I consolidate?", "am I over-exposed to small cap?", "portfolio review", "rebalance my portfolio", or asks about their overall allocation quality. Do NOT use for single-fund analysis — that's the analyze-mutual-fund skill. Do NOT use for category recommendations — that's the recommend-mutual-funds skill.
---

# Portfolio health check

## When this applies

The user wants a structural review of their overall mutual fund portfolio — not a single fund lookup, and not category suggestions. Phrasings:

- "review my portfolio"
- "is my portfolio diversified enough?"
- "do I have too many funds?"
- "am I over-exposed to small cap?"
- "should I consolidate my funds?"
- "any overlap in my mutual funds?"
- "is my allocation right for my age?"
- "rebalance suggestions"
- "I have 12 funds, is that too many?"

---

## Workflow

### Step 1: Pull portfolio data

```
portfolio_view(asset_type='mf')
```

This returns all MF holdings with scheme names, categories, plan types, current values, and allocation percentages.

If the response is `no_data`, tell the user they need to upload a CAS PDF or add holdings first. Do not proceed.

### Step 2: Pull profile context (if available)

```
portfolio_view(asset_type='all')
```

This gives age, income, risk tolerance, and other asset classes — useful for framing allocation advice. If not available, proceed without it but note that recommendations would be more precise with profile data.

### Step 3: Run the diagnostic checklist

Evaluate the portfolio against each check below. Report findings with severity markers.

---

## Diagnostic checklist

### 1. Category concentration

**Check:** Does any single SEBI category exceed 40% of MF portfolio value?

| Finding | Severity |
|---------|----------|
| One category > 50% | 🔴 High concentration risk |
| One category 40–50% | 🟡 Consider rebalancing |
| All categories < 40% | 🟢 Well spread |

**Action if flagged:** Name the over-weighted category, state the percentage, suggest what category could balance it (e.g., "60% in small cap — consider adding large cap or flexi cap for stability").

### 2. Cap allocation balance

**Check:** What's the large/mid/small split for equity funds?

Reference ranges (moderate risk profile):
- Large cap exposure: 40–60%
- Mid cap exposure: 15–30%
- Small cap exposure: 10–25%

Adjust if user's risk profile is known:
- Conservative → tilt large cap (60%+), small cap < 10%
- Aggressive → small/mid can be higher, but flag if > 50% combined

### 3. Fund count

| Holding count | Assessment |
|---------------|-----------|
| 1–3 funds | 🟡 Low — may be under-diversified within equity |
| 4–8 funds | 🟢 Sweet spot for most retail investors |
| 9–12 funds | 🟡 Getting crowded — check for overlap |
| 13+ funds | 🔴 Likely redundant — consolidation recommended |

**Action if 9+:** Identify pairs that overlap heavily (same category, same AMC, or both tracking same benchmark). Suggest which to exit based on expense ratio and track record.

### 4. Category overlap / duplication

**Check:** Are there multiple funds in the exact same sub-category?

- 2 flexi cap funds from different AMCs → mild overlap, acceptable if intentional
- 2 Nifty 50 index funds → 🔴 pure duplication, exit the one with higher expense ratio
- 3 small cap funds → 🟡 probably redundant unless AUM-diversifying

**Action if flagged:** Name the duplicates, compare their expense ratios, suggest keeping the cheaper/more consistent one.

### 5. Plan type audit

**Check:** Are any holdings in Regular plans?

| Finding | Severity |
|---------|----------|
| Any Regular plan holding | 🔴 Paying unnecessary commission |
| All holdings Direct | 🟢 Optimal |

**Action if flagged:** For each Regular plan holding, state the scheme name and recommend switching to the Direct variant. Note that switching triggers a redemption (capital gains event) — flag exit load and holding period.

### 6. Expense ratio audit

**Check:** Are any funds significantly more expensive than category peers?

| Category | Typical ER (Direct) | Flag threshold |
|----------|---------------------|----------------|
| Index / ETF | 0.05–0.20% | > 0.30% |
| Large cap | 0.30–0.80% | > 1.2% |
| Flexi / Multi cap | 0.40–1.0% | > 1.5% |
| Small cap | 0.40–1.0% | > 1.5% |
| Liquid / debt | 0.10–0.30% | > 0.5% |

**Action if flagged:** Name the expensive fund, state its ER, and note what cheaper alternatives in the same category look like (but don't search for them — that's `recommend-mutual-funds` territory if the user asks).

### 7. Fund age / track record

**Check:** Are any funds younger than 3 years?

- < 3 years → 🟡 Insufficient track record to assess consistency
- Flag NFOs (new fund offers) or funds with < 1 year history as higher uncertainty

### 8. AMC concentration

**Check:** Is more than 50% of portfolio value with a single AMC?

- > 50% in one AMC → 🟡 Operational risk (unlikely to matter, but worth noting)
- Well spread across 3+ AMCs → 🟢

---

## Step 4: Present findings

Structure the response as:

1. **Portfolio snapshot** — total value, fund count, top 3 categories by allocation
2. **Findings** — one section per flagged item (🔴 items first, then 🟡, then 🟢 as brief confirmation)
3. **Action items** — numbered list of recommended changes, ordered by impact

Keep it concise. Don't list every fund's details — focus on the flags and actions.

---

## Step 5: Offer follow-ups

After the review, offer natural next steps:

- "Want me to suggest large cap funds to rebalance?" → triggers `recommend-mutual-funds`
- "Want me to compare your two flexi cap funds to decide which to keep?" → triggers `analyze-mutual-fund`
- "Want me to check if your allocation matches your retirement goal?" → triggers goal-related reasoning

---

## Notes and edge cases

- If the user has only 1–2 funds, the review is simple but still useful (plan type check, expense check, concentration check). Don't skip it — just note that diversification checks need more holdings.
- If portfolio data doesn't include category/sub_category metadata, use `mf_search` on scheme names to enrich it. But only do this for holdings where the category is missing — don't re-search the entire portfolio.
- Never fabricate holdings or metrics. If `portfolio_view` returns limited data, work with what's there and note what's missing.
- This skill does NOT rebalance or execute trades. It diagnoses and recommends. The user acts on it.
- If the user asks "rebalance my portfolio", treat it as a review + action items, not as an instruction to move money. Arth cannot execute transactions.
