---
name: nps-lookup
description: Look up NPS (National Pension Scheme) fund NAV, performance, historical data, or compare NPS fund managers. Use when the user asks about NPS funds, NPS NAV, NPS returns, NPS performance, "how is my NPS doing", "which NPS fund manager is best", "compare NPS PFMs", "NPS Tier I vs Tier II", "SBI NPS", "HDFC NPS", or any query about India's National Pension Scheme fund performance. Do NOT use for mutual funds — use analyze-mutual-fund or recommend-mutual-funds instead.
---

# Looking up NPS fund data

## Knowledge Base Reference

For regulatory, tax, withdrawal, switching, and policy questions, use the `nps-advisory` skill (which calls `knowledge_search` with `domain="nps"`). This skill is only for fund performance data via `nps_lookup`.

## When this applies

The user is asking about NPS (National Pension Scheme) funds — NAV, returns, fund manager comparison, or historical performance. Phrasings:

- "what is the NAV of my NPS fund?"
- "how is SBI NPS performing?"
- "compare HDFC vs SBI NPS equity funds"
- "which NPS fund manager has the best returns?"
- "show me NPS Tier I equity fund performance"
- "NPS historical NAV for the last 6 months"
- "what are the NPS fund options?"
- "is NPS giving good returns?"

If the user is asking about mutual funds, use `analyze-mutual-fund` or `recommend-mutual-funds` instead.
If the user is asking about NPS rules, tax, withdrawal, exit, or "should I invest in NPS" — see the `nps-advisory` skill instead.

## Background: NPS scheme codes

NPS funds use scheme codes in the format `SMxxxyyy` (e.g., SM001001). The numbering maps to:

- **PFM (Pension Fund Manager)**: SBI (001), UTI (002), Kotak (003), ICICI (005), Birla (007), HDFC (008), Tata (010), Max (011), Axis (013), DSP (014)
- **Scheme types**: Central Govt, State Govt, Scheme E (Equity), Scheme C (Corporate Bonds), Scheme G (Govt Securities), Scheme A (Alternate), Tier I, Tier II

The agent does NOT need to memorize these — use `nps_lookup(action="search")` to find codes.

## Workflow

### 1. User asks about a specific NPS fund or PFM

1. **Search for the scheme code**:
   ```
   nps_lookup(action="search", query="<PFM name or fund type>", limit=10)
   ```
   Use keywords from the user's question — PFM name (SBI, HDFC), scheme type (equity, govt, corporate), tier (Tier I, Tier II).

2. **Get detailed NAV + returns**:
   ```
   nps_lookup(action="nav", scheme_code="<code from search>")
   ```
   Returns latest NAV and period returns (1D, 7D, 1M, 3M, 6M, 1Y, 3Y, 5Y).

3. **Present the result.** Lead with the fund name, PFM, and current NAV. Then show returns across periods. Note:
   - Positive/negative trends
   - How it compares to other PFMs (if the user asked)

### 2. User wants to compare NPS fund managers

1. **Search for each PFM's relevant scheme** (e.g., Scheme E Tier I for equity comparison):
   ```
   nps_lookup(action="search", query="SBI Scheme E Tier I")
   nps_lookup(action="search", query="HDFC Scheme E Tier I")
   ```

2. **Compare them side by side**:
   ```
   nps_lookup(action="compare", scheme_codes=["SM001003", "SM008001", "SM003003"])
   ```
   Max 5 funds per comparison.

3. **Present as a table** with NAV, 1Y, 3Y, 5Y returns. Highlight the best performer in each period.

### 3. User asks about NPS historical performance or trends

1. **Get historical data**:
   ```
   nps_lookup(action="historical", scheme_code="<code>", last_n=90)
   ```
   Use `last_n=30` for 1 month, `last_n=90` for 3 months, `last_n=365` for 1 year.

2. **Summarize the trend** — is it going up, down, or sideways? What's the change over the period?

### 4. User asks "what NPS funds are available" or "list all PFMs"

1. **Get all funds**:
   ```
   nps_lookup(action="all_funds")
   ```

2. **Present grouped by PFM** with scheme count. Offer to drill into a specific PFM or scheme type.

### 5. User asks "how is my NPS doing?" (portfolio-level with allocation)

In NPS, a subscriber's corpus is **split across multiple schemes** based on their chosen allocation. A single NPS account typically holds 2-4 schemes under the same PFM:

- E.g., 75% Scheme E (Equity) + 15% Scheme G (Govt Bonds) + 10% Scheme C (Corporate Bonds)

This means "my NPS performance" is a **weighted blend** of multiple scheme NAVs.

#### Information to collect from the user

If you don't already know, ask:
1. **PFM** — which fund manager? (SBI, HDFC, ICICI, Kotak, etc.)
2. **Tier** — Tier I or Tier II?
3. **Allocation** — what's their E:C:G:A split? (e.g., "75:10:15:0" or "I chose aggressive/Active Choice")
4. **Choice type** — Active Choice or Auto Choice (lifecycle)?

If they say "Auto Choice" with their age, you can infer the allocation:
- **Aggressive (LC75)**: E starts at 75%, reduces by 4% per year after age 35
- **Moderate (LC50)**: E starts at 50%, reduces by 2% per year after age 35
- **Conservative (LC25)**: E starts at 25%, reduces by 1% per year after age 35

#### Workflow for blended portfolio view

1. **Search for all relevant schemes** under their PFM + Tier:
   ```
   nps_lookup(action="search", query="<PFM> Scheme E Tier I")
   nps_lookup(action="search", query="<PFM> Scheme C Tier I")
   nps_lookup(action="search", query="<PFM> Scheme G Tier I")
   ```

2. **Get NAV + returns for each scheme**:
   ```
   nps_lookup(action="nav", scheme_code="<E code>")
   nps_lookup(action="nav", scheme_code="<C code>")
   nps_lookup(action="nav", scheme_code="<G code>")
   ```

3. **Compute weighted blended returns** using their allocation percentages:
   ```
   Blended 1Y return = (E_weight × E_1Y) + (C_weight × C_1Y) + (G_weight × G_1Y)
   ```
   Do this for each period (1Y, 3Y, 5Y). Present both the blended return AND the per-scheme breakdown.

4. **Present the result** as:
   - Overall blended portfolio return (weighted)
   - Per-scheme breakdown table showing NAV, weight, and returns
   - Observation on which scheme is dragging/boosting performance

#### Example response shape

> Your NPS portfolio (HDFC, Tier I, Active Choice):
>
> | Scheme | Allocation | NAV | 1Y | 3Y | 5Y |
> |--------|-----------|-----|-----|-----|-----|
> | Scheme E (Equity) | 75% | ₹52.52 | 18.2% | 11.8% | 11.5% |
> | Scheme C (Corporate) | 10% | ₹38.41 | 8.1% | 6.9% | 7.2% |
> | Scheme G (Govt Sec) | 15% | ₹34.12 | 7.5% | 6.2% | 6.8% |
>
> **Blended returns**: 1Y: 15.6% | 3Y: 10.5% | 5Y: 10.3%
>
> Your equity allocation (75%) is driving most of the returns. The govt bond portion provides stability but pulls the average down slightly.

#### If the user doesn't know their allocation

- Ask: "Do you know your E:C:G split? You can check it on the NPS CRA portal or your last NPS statement."
- If they can't find it, offer to show returns for each scheme individually so they can at least see how each component is doing.
- If they say "I chose Auto Choice", ask their age and infer the allocation from the lifecycle formula above.

### 6. Regulatory questions during fund lookup

If while looking up fund data the user also asks about rules (exit, switching, allocation limits), call `knowledge_search(action="search", domain="nps", query="<topic>")` to get the current regulation. Do not answer regulatory questions from memory — NPS rules have changed significantly. See the `nps-advisory` skill for the full workflow.

## Linking with the user's NPS holdings

If the user says "how is *my* NPS doing" and you know their NPS details (PFM, tier, allocation from profile or prior conversation), go directly to the blended portfolio workflow above. If you don't know their details, ask for PFM, tier, and allocation split.

## Key NPS concepts

**Do NOT hardcode NPS rules from memory.** For any regulatory fact (exit rules, annuity %, equity limits, tax treatment), call `knowledge_search(action="search", domain="nps", query="<topic>")`.

The only structural facts the agent needs to know for tool usage:
- NPS has Tier I (retirement) and Tier II (voluntary/liquid) accounts
- Funds are split across asset classes: E (equity), C (corporate bonds), G (govt securities), A (alternatives)
- Each subscriber has one PFM (Pension Fund Manager) per tier
- Active Choice = user picks allocation; Auto Choice = lifecycle-based
- Scheme codes follow `SMxxxyyy` format — use `nps_lookup(action="search")` to find them

For everything else — exit age, annuity requirements, equity caps, tax deductions, MSF rules, partial withdrawal conditions — **always consult the knowledge base**.

## Notes on tool behavior

- NPS NAV data is updated twice daily (11 AM and 11 PM IST). If today's NAV shows yesterday's date, that's normal.
- If `nps_lookup` returns an error for a scheme code, ask the user to confirm their PFM and scheme type. Don't guess.
- The data source is npsnav.in (pulls from NSDL/Protean) — same data as the official NPS CRA website.
- Do NOT fabricate NAV values or returns from training data. Always use the tool.
