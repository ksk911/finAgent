---
name: analyze-mutual-fund
description: Look up details, returns, risk, performance, SIP simulation, or any metric for a specific mutual fund the user mentions or owns. Use when the user asks "tell me about X fund", "how is X performing", "what are the returns on X", "is X risky", "show me X fund", "how is my X doing", or names a specific fund for analysis. Do NOT use when the user is asking for category recommendations like "best liquid funds" — that's the recommend-mutual-funds skill.
---

# Analyzing a specific mutual fund

## When this applies

The user has named a specific fund (or referenced one they own). Phrasings:

- "tell me about Parag Parikh Flexi Cap"
- "how has SBI Small Cap performed?"
- "is Axis Bluechip risky?"
- "what are the returns on HDFC Flexi Cap?"
- "how is my Mirae Asset doing?" (uses `portfolio_view` first, then this skill)
- "SIP simulation for ICICI Prudential Bluechip"

If the user wants suggestions for a category, use `recommend-mutual-funds` instead.

## Workflow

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

## Linking with the user's own holdings

If the user phrasing implies they own the fund ("how is *my* X doing", "my SIP in X"), call `portfolio_view(asset_type='mf', match='X')` first to pull their holding-specific data (units, invested value, XIRR), then proceed with `mf_search` + `mf_analyze` for the public metrics. Combine the two views in the response — their actual position plus the fund's public performance.

## Notes and edge cases

- If `mf_search` returns no matches for a clearly-spelled name, say the fund wasn't found and ask the user to confirm or share the AMC. Don't guess from training data.
- For fund names with abbreviations (PPFAS, SBI Magnum, etc.), search the abbreviation; if it returns nothing, fall back to the expanded form ("Parag Parikh", "SBI Magnum Equity").
- AMFI codes are integers but treat them as opaque strings — don't do arithmetic with them.
