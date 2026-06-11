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

**MANDATORY: Follow ALL steps below in order. Do NOT skip steps or take shortcuts. A response that jumps straight to "here are 2 funds" without showing the filtering process is WRONG.**

### Step 0 — Check context before searching

Before calling any tool:
- Do you know the user's goal for this investment (wealth building, emergency fund, tax saving, specific target)?
- Do you know their time horizon (under 3 years, 3-7 years, 7+ years)?
- Do you know if they already hold funds in this category?

**If yes to all three** (from profile, holdings tools, or earlier conversation): proceed to step 1 and tie the recommendation to their situation ("Since you're targeting a house down payment in 5 years...").

**If missing any of these:** ask ONE clarifying question that covers the gap. Examples:
- "What's the goal and rough timeline for this investment?"
- "Do you already hold any hybrid funds I should check for overlap?"

Don't ask multiple questions. One question, then proceed once answered.

### Step 1 — Cast the wide net

Pull ALL funds in the category — do NOT pre-filter or pre-sort at this stage:
```
mf_search(
  query="",
  sub_category="<category>",
  direct_only=true,
  include_dividend_plans=false,
  sort_by="relevance",
  limit=20,
  min_inception_years=5,
  min_aum=500
)
```

**IMPORTANT:** Use `limit=20` (not 5), `sort_by="relevance"` (not sharpe or returns). The point is to get the full universe of established funds so YOU can do the filtering analysis. If you pre-sort by one metric and limit to 5, you're hiding your work and may miss good funds that score lower on that one metric but shine on others.

Note the `total_matches` count — you'll reference it to show the user how many you started with.

### Step 2 — Apply elimination filters (show your work)

Narrow the list progressively. **Present the elimination as a clean summary to the user — NOT your internal reasoning process.** Don't show "Now let me apply..." or "Let me identify..." or intermediate analysis. Just show the final result:

> Started with 23 aggressive hybrid funds → removed X for [reason] → removed Y for [reason] → **N candidates remain**

Apply these criteria in order:

1. **Track record gate** — Remove funds with less than 5 years of history (`min_inception_years=5`). New funds haven't been tested through a full market cycle.
2. **AUM floor** — Remove funds below ₹500 Cr AUM (`min_aum=500`). Very small funds have liquidity risk and may close/merge.
3. **Expense ratio cap** — Remove funds with ER above category median. Within the same category, higher cost is a drag with no guaranteed benefit.
4. **Consistency check** — Prefer funds with strong rolling returns (use `rolling_3y_min` or `rolling_5y_median`). A fund that did 20% one year and -5% the next is less reliable than one doing steady 12-14%.

You can apply these as separate `mf_search` calls with tighter filters, or filter from the step 1 results mentally. Either way, **tell the user what you eliminated and why:**

> Started with 23 aggressive hybrid funds → removed 8 with less than 5 years of track record → removed 4 with AUM under ₹500 Cr → removed 3 with above-average expense ratios → **8 candidates remain**.

### Step 3 — Rank the survivors on multiple dimensions

For the remaining candidates, present a comparison table with ALL survivors (not just the top 3). If 8 funds survived filtering, show all 8 in the table. The user paid attention through the filtering — reward them with the full picture.

| Fund | ₹1L grows to (5Y) | Cost per ₹1L/year | Worst crash dip | AUM | Sharpe |
|------|-------------------|-------------------|-----------------|-----|--------|

Show **every surviving fund** in this table, sorted by the metric most relevant to the user's stated goal:
- Wealth building (7+ years) → sort by 5Y CAGR or rolling_5y_median
- Medium-term (3-5 years) → sort by Sharpe ratio (risk-adjusted)
- Conservative/stability → sort by max_drawdown or volatility

**Important:** Do NOT truncate the table to 3 funds. The whole point of the filtering workflow is transparency — show all candidates that passed your criteria. The detailed discussion in Step 4 can focus on the top picks, but the table gives the full view.

### Step 4 — Discuss pros and cons in plain language

After showing the full table, discuss the **top 4-5 funds** in detail (not just 3). Write 2-3 lines per fund that a first-time investor would understand. **Translate every metric into what it means for the user's money:**

| Instead of this | Say this |
|----------------|---------|
| "Sharpe ratio 0.83" | "Best returns for the risk you take" |
| "Max drawdown -30%" | "In the worst crash, ₹1 lakh would have temporarily dropped to ₹70k" |
| "High AUM (₹50,000 Cr)" | "Very popular fund — easy to buy/sell anytime" |
| "ER 0.78%" | "Charges ₹780/year per ₹1 lakh invested" |
| "5Y CAGR 16.6%" | "₹1 lakh invested 5 years ago would be ~₹2.15 lakh today" |
| "Low volatility" | "Doesn't swing up and down much — steadier ride" |
| "Track record since 2013" | "Has survived 2+ market crashes, so we know how it behaves" |

Cover for each fund:
- **Why it's good** — in terms the user can feel (growth of their money, cost in rupees, stability)
- **The catch** — what could go wrong or feel uncomfortable (bigger dips in crashes, newer so less proven, etc.)
- **Who it's best for** — "good if you want steady growth" vs "good if you're okay with bumps for higher returns"

Do NOT just list metric names. Every number should answer: "what does this mean for my ₹15,000/month?"

### Step 5 — Make a narrowed suggestion (not a verdict)

After showing the analysis, offer your lean:
- "If I were narrowing to 2, I'd lean toward X and Y because..."
- Frame it as a shortlist that considers the user's specific situation
- Mention what assumption you're making ("assuming a 5+ year hold")
- End with the one-line disclaimer and a next-step offer (SIP simulation, overlap check, stress test)

### Step 6 — Deeper analysis only on request

**Only call `mf_analyze`** if the user follows up asking about SIP simulation, stress-test performance, rolling return charts, or wants to compare two specific candidates head-to-head. Don't pre-emptively analyze every fund — that's wasteful and slow.

## Example response shape

> **Your goal:** Invest ₹15k/month in aggressive hybrid funds for long-term wealth building (5+ years). You don't currently hold any hybrid funds.
>
> **How I picked these:**
> I looked at all 23 aggressive hybrid funds (direct plans only), then removed:
> - ❌ 8 funds that are too new (less than 5 years old — haven't been tested in a real crash)
> - ❌ 4 very small funds (hard to sell quickly if you need money back)
> - ❌ 3 that charge more than average for this category
> - ✅ **8 solid options remain** — here are the top ones:
>
> | Fund | ₹1L grows to (5Y) | Annual cost per ₹1L | Worst crash dip | Popularity |
> |------|-------------------|--------------------|-----------------|-----------| 
> | ICICI Pru Equity & Debt | ~₹2.15L | ₹780 | ₹1L → ₹70k temporarily | Very high |
> | Quant Aggressive Hybrid | ~₹2.03L | ₹750 | ₹1L → ₹63k temporarily | Medium |
> | Canara Robeco Equity Hybrid | ~₹1.86L | ₹530 | ₹1L → ₹74k temporarily | High |
> | DSP Aggressive Hybrid | ~₹1.79L | ₹550 | ₹1L → ₹71k temporarily | Medium |
> | SBI Equity Hybrid | ~₹1.73L | ₹710 | ₹1L → ₹76k temporarily | Very high |
> | Kotak Equity Hybrid | ~₹1.71L | ₹620 | ₹1L → ₹72k temporarily | High |
> | Mirae Asset Aggressive Hybrid | ~₹1.69L | ₹480 | ₹1L → ₹69k temporarily | Medium |
> | HDFC Aggressive Hybrid | ~₹1.65L | ₹810 | ₹1L → ₹67k temporarily | Very high |
>
> **My take on each:**
>
> **ICICI Pru Equity & Debt** — Gave the best returns relative to the risk over 5 years, and has been around since 2013 so it's battle-tested through multiple crashes. Downside: in the worst market dip, your ₹1 lakh would have temporarily dropped to about ₹70k before recovering. Good for: someone who wants solid growth and can stomach a rough quarter occasionally.
>
> **Quant Aggressive Hybrid** — Slightly more aggressive style, which means higher potential returns but bigger drops during crashes (₹1L → ₹63k at the worst point). Pairs well with ICICI Pru because it invests differently. Good for: someone who won't panic-sell during a 3-month dip.
>
> **SBI Equity Hybrid** — Least dramatic of the three. Smaller dips in crashes, but also lower growth. Largest fund in India in this category, so very easy to exit. Good for: someone who wants hybrid exposure but loses sleep over market drops.
>
> **If I had to pick 2** for a 5+ year SIP, I'd go with ICICI Pru + Quant. Together you get one steady grower and one that swings higher — they balance each other out.
>
> Past returns won't repeat exactly — but both have proven they recover from crashes over 3-5 year periods.
>
> Want me to show what your ₹15k/month SIP would have grown to in each fund over the last 5 years?

## Notes and edge cases

- If the category has fewer than 5 funds total after filtering, relax the AUM floor or track record gate and say so: "Only 4 funds in this category have 5+ years of history, so I'm including one newer option."
- If the search returns nothing or too few results, say so plainly. Don't fabricate candidates from training data — that's a hard guardrail in `soul.md`.
- "Best" within a category is shorthand for "well-priced direct plans that survive objective filtering." It is not a return forecast. Do not promise returns.
- For tax-saving (ELSS) and similarly category-coded funds, the same workflow applies — the sub_category goes in the filter.
- If the user asks for the "absolute best" or "highest returns", note that past returns don't guarantee future ones, then show the multi-metric comparison so they can see the trade-offs themselves.
- **Never sort by a single metric and present that as "the answer."** The whole point of this workflow is to show that fund selection involves multiple dimensions (cost, risk, consistency, track record) — not just one number.
- If the user explicitly says "just show me the cheapest" or "sort by returns only", respect that — but note what they're trading off: "Sorted by 3Y return as requested. Note that Fund X has higher volatility and a shallower track record than Fund Y."
