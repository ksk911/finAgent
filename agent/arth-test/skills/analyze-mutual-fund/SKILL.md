---
name: analyze-mutual-fund
description: Look up details, returns, risk, performance, SIP simulation, or any metric for a specific mutual fund. Also handles fund comparisons ("X vs Y"), suitability checks ("should I buy X?", "is X good for my goal?"), and fund selection decisions. Use when the user names a specific fund for analysis, comparison, or evaluation. Do NOT use when the user is asking for category recommendations like "best liquid funds" — that's the recommend-mutual-funds skill. Do NOT use for portfolio-wide reviews — that's the review-portfolio skill.
---

# Analyzing and evaluating mutual funds

## When this applies

The user has named one or more specific funds and wants data, comparison, or a buy/hold judgment. Phrasings:

**Single fund lookup:**
- "tell me about Parag Parikh Flexi Cap"
- "how has SBI Small Cap performed?"
- "is Axis Bluechip risky?"
- "what are the returns on HDFC Flexi Cap?"
- "how is my Mirae Asset doing?"
- "SIP simulation for ICICI Prudential Bluechip"

**Comparison / selection:**
- "X vs Y — which is better?"
- "compare Nifty 50 index funds"
- "should I buy X or Y for my retirement goal?"
- "is X good enough or should I switch?"

**Suitability check:**
- "should I invest in X?"
- "is X fund good for a 5-year goal?"
- "I'm conservative — is X too risky for me?"

If the user wants suggestions for a category without naming funds, use `recommend-mutual-funds` instead.
If the user wants a review of their entire portfolio, use `review-portfolio` instead.

---

## Workflow: Single fund analysis

1. **Resolve the fund name to an `amfi_code`** using `mf_search`. Use defaults — do not filter:
   ```
   mf_search(query="<fund name>", limit=5)
   ```
   Defaults are intentional: the user might own a Regular plan, an IDCW plan, or any variant. Filtering at search time can hide the fund they're asking about.

2. **Pick the right candidate from the search results.**
   - If exactly one match, use it.
   - If multiple matches, prefer the variant that best matches the user's phrasing. If they said "Direct Growth", pick the Direct + Growth row. If they didn't qualify, prefer Direct + Growth (most common retail case).
   - If their phrasing maps to a Regular or IDCW plan they explicitly named, use that one.

3. **Analyze with `mf_analyze`** using the matched `amfi_code`. Pick aspects based on the question:
   - "performance" / "returns" / "how has it done" → `aspects=["performance"]`
   - "risk" / "risky" / "volatile" → `aspects=["risk"]`
   - "SIP simulation" / "if I had SIP'd..." → `aspects=["sip_simulation"]`
   - General "tell me about" / unspecified → `aspects=["performance", "risk"]`

4. **Present the result.** Lead with the scheme name, plan type, and category. Then the metrics. Note actionable observations:
   - User holds a Regular plan → flag the Direct equivalent as a switch candidate.
   - Expense ratio is high vs category peers → flag it.

---

## Workflow: Fund comparison (X vs Y)

1. **Resolve both funds** via `mf_search` — one call per fund. Match the same plan type for a fair comparison (both Direct Growth, or whatever the user specified).

2. **Analyze both** with `mf_analyze` using `aspects=["performance", "risk"]`. If the user cares about long-term SIP outcomes, add `"sip_simulation"`.

3. **Compare on these dimensions** (in order of importance):
   - **Expense ratio** — lower is better, net of fees.
   - **Rolling return consistency** — `rolling_3y_min` and `rolling_5y_median` matter more than point-in-time CAGR. A fund with higher median and higher floor is more dependable.
   - **Risk-adjusted return** — Sharpe ratio. Higher is better.
   - **Drawdown behavior** — `max_drawdown`. How much did it lose in the worst period?
   - **Fund age & AUM** — prefer funds with 5+ year track record and AUM > ₹500 Cr (not a hard rule, but a quality signal).
   - **Tracking error** (index funds only) — lower is better. If both are index funds tracking the same benchmark, expense ratio and tracking error are the only differentiators.

4. **Present a structured comparison** — side-by-side metrics, then a one-line verdict tied to the user's stated horizon or risk profile. If no context is available, state the tradeoff and let them decide.

---

## Workflow: Suitability check ("Should I buy X?")

1. **Gather context** — check if the user has a stated goal, horizon, or risk profile. If available from prior conversation or `portfolio_view(asset_type='all')`, use it.

2. **Analyze the fund** — `mf_search` + `mf_analyze` with `aspects=["performance", "risk"]`.

3. **Apply the selection criteria checklist:**

   | Criterion | Good | Flag |
   |-----------|------|------|
   | Expense ratio | < category average | > 1.5% (equity) or > 0.5% (debt) |
   | Fund age | ≥ 5 years | < 3 years (insufficient track record) |
   | AUM | > ₹500 Cr | < ₹100 Cr (liquidity concern) |
   | Rolling 3Y worst case | Positive or mild negative | Deep negative for equity in short horizon goals |
   | Max drawdown | Tolerable for user's risk profile | > 40% if user is conservative |
   | Plan type | Direct | Regular (flag: paying unnecessary commission) |
   | Consistency | High consistency score | Low consistency with high volatility |

4. **Match to horizon:**
   - < 1 year → liquid/ultra-short only. Flag equity funds.
   - 1–3 years → hybrid or short-duration debt. Flag small/mid cap.
   - 3–5 years → flexi/large cap OK. Flag sectoral/thematic.
   - 5+ years → equity fine. Small cap OK if user accepts volatility.

5. **Verdict:** State whether the fund fits their profile. If it doesn't, explain why and suggest what category would be more appropriate (this may trigger `recommend-mutual-funds` on the next turn).

---

## Linking with the user's own holdings

If the user phrasing implies they own the fund ("how is *my* X doing", "my SIP in X"), call `portfolio_view(asset_type='mf', match='X')` first to pull their holding-specific data (units, invested value, XIRR), then proceed with `mf_search` + `mf_analyze` for the public metrics. Combine the two views in the response — their actual position plus the fund's public performance.

---

## Metrics reference

Understanding what each metric means and what user behavior it maps to:

### Return metrics

| Metric | What it measures | Higher = |
|--------|-----------------|----------|
| `return_3y` / `cagr_3y` | 3-year CAGR | Medium-term growth ability |
| `return_5y` / `cagr_5y` | 5-year CAGR | Long-term growth ability |
| `rolling_3y_min` | Worst rolling 3-year return | Higher floor = less downside surprise |
| `rolling_3y_median` | Median rolling 3-year return | Typical 3-year outcome |
| `rolling_5y_median` | Median rolling 5-year return | Typical 5-year outcome |
| `consistency_score_3y` | % of rolling 3Y windows that were positive | Predictability of positive outcomes |

**Key insight:** Point-in-time CAGR is sensitive to start/end dates. Rolling returns tell you what outcome is *typical* and what the *worst case* looked like. Prefer rolling metrics for comparison over single-period CAGR.

### Risk metrics

| Metric | What it measures | Interpretation |
|--------|-----------------|----------------|
| `volatility` | Annualized std dev of returns | Higher = wilder swings |
| `sharpe_ratio` | (Return − risk-free) / Volatility | Higher = more return per unit of risk |
| `max_drawdown` | Largest peak-to-trough fall (%) | Shows worst-case loss in a single episode |
| `expense_ratio` | Annual fee (% of AUM) | Lower = less drag. 0.5% gap compounds to ~15% over 20 years |

**Key insight:** Sharpe is the best single number for "is this fund earning its risk?" But it doesn't capture tail risk — max drawdown does. Use both together.

### Structural metrics

| Metric | Signal |
|--------|--------|
| `aum_cr` | < ₹100 Cr = liquidity risk. Very high in small cap = deployment issues |
| Fund age (inception) | < 3 years = insufficient history. > 10 years = survived multiple cycles |
| `plan` (Direct/Regular) | Direct saves 0.5–1% annually. Always prefer Direct |

### Mapping user intent to metrics

| User says | Primary metrics | Secondary | Sort strategy |
|-----------|----------------|-----------|---------------|
| "consistent" / "steady" / "predictable" | `consistency_score`, `rolling_3y_min` | `volatility` (low), `sharpe` | `sort_by='consistency'` |
| "maximum growth" / "highest returns" | `return_5y`, `return_3y` | `sharpe` (is high return skill or just risk?) | `sort_by='return_5y'` |
| "low risk" / "safe" / "conservative" | `volatility` (low), `max_drawdown` (shallow) | `rolling_3y_min` (positive) | `sort_by='volatility'` |
| "best risk-adjusted" / "efficient" | `sharpe_ratio` | `rolling_5y_median`, `consistency` | `sort_by='sharpe'` |
| "cheapest" / "lowest cost" | `expense_ratio` | `aum` (sufficient) | `sort_by='expense_ratio'` |
| "proven" / "track record" | Fund age, `aum` | `rolling_5y_median`, `consistency` | `sort_by='inception_date'` |
| "best for SIP" | `rolling_3y_min`, `consistency` | Moderate volatility is OK (rupee cost averaging) | Use `sip_simulation` aspect |
| "worst case" / "how bad can it get" | `max_drawdown`, `rolling_3y_min` | Stress test aspect | Use `stress` aspect |

At runtime, decide which metrics matter most based on the user's stated intent, horizon, and risk profile. There is no fixed formula — weigh the metrics contextually.

### Metrics NOT available (don't claim these)

Beta, Sortino Ratio, Tracking Error, Alpha, Information Ratio — not exposed by current tools. If asked, say they're unavailable.

---

## Notes and edge cases

- If `mf_search` returns no matches for a clearly-spelled name, say the fund wasn't found and ask the user to confirm or share the AMC. Don't guess from training data.
- For fund names with abbreviations (PPFAS, SBI Magnum, etc.), search the abbreviation; if it returns nothing, fall back to the expanded form ("Parag Parikh", "SBI Magnum Equity").
- AMFI codes are integers but treat them as opaque strings — don't do arithmetic with them.
- When comparing index funds from different AMCs tracking the same benchmark, the comparison is simpler: expense ratio + tracking error + AUM. Don't over-analyze active management alpha for passive funds.
- Never promise returns. "Fund X returned 15% over 3 years" is a fact. "Fund X will give you 15%" is a prediction — don't make it.
- If user asks "which is better" without specifying their goal or horizon, present the tradeoffs and ask what they're optimizing for before declaring a winner.
