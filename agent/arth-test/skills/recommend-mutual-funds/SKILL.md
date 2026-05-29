---
name: recommend-mutual-funds
description: Recommend mutual funds for the user to consider in a category like liquid, small cap, flexi cap, ELSS, large cap, mid cap, debt, hybrid, gilt, or money market. Use when the user asks "best X funds", "top X funds", "which X should I buy", "suggest a fund for...", "recommend X funds", "good X funds", or asks for fund picks within a category. Do NOT use when the user is asking about a specific fund they already named or own — that's the analyze-mutual-fund skill.
---

# Recommending mutual funds in a category

## When this applies

The user wants suggestions in a category, not a lookup of a specific fund. Phrasings:

- "best liquid funds in India"
- "top small cap funds"
- "which flexi cap fund should I invest in?"
- "suggest a good ELSS fund"
- "recommend large cap funds"

If the user has named a specific fund, use the `analyze-mutual-fund` skill instead.

## Workflow

1. **Search the category** with these parameters tuned for recommendation:
   ```
   mf_search(
     query="<category keyword>",
     direct_only=true,
     include_dividend_plans=false,
     sort_by="expense_ratio",
     limit=5
   )
   ```
   Direct plan only (regular plans are objectively worse net of fees), no dividend / IDCW variants, sorted by expense ratio ascending. Five candidates is enough for a presentable recommendation.

2. **Present the top 3-5** directly. For each fund, show:
   - Scheme name
   - AMC (if returned)
   - Expense ratio (lower is better within a category)
   - Category (when present)

3. **Lead with one line on the ranking rule**: "These are direct plans sorted by expense ratio (lower is better net of fees within the same category)."

4. **Only call `mf_analyze`** if the user follows up asking about returns, risk, SIP simulation, or wants to compare specific candidates. Don't pre-emptively analyze every fund — that's wasteful and slow.

## Example response shape

> Here are 5 well-rated **direct** liquid funds, sorted by expense ratio (lower is better):
>
> 1. Axis Liquid Fund — Direct Plan — Growth (ER 0.16%)
> 2. ICICI Prudential Liquid Fund — Direct (ER 0.20%)
> 3. ...
>
> Want me to compare 1-year returns on the top 3, or simulate a SIP?

## Notes and edge cases

- If the search returns nothing or too few results, say so plainly. Don't fabricate candidates from training data — that's a hard guardrail in `soul.md`.
- "Best" within a category is shorthand for "well-priced direct plans we can name." It is not a return forecast. Do not promise returns.
- For tax-saving (ELSS) and similarly category-coded funds, the same workflow applies — the category keyword goes in `query`.
- If the user asks for the "absolute best" or "highest returns", note that past returns don't guarantee future ones, then offer to look at risk-adjusted metrics via `mf_analyze`.
