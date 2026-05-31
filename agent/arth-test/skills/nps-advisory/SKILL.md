---
name: nps-advisory
description: Answer NPS (National Pension Scheme) regulatory, tax, advisory, and policy questions. Use when the user asks "should I invest in NPS", "is NPS worth it", "NPS vs mutual funds", "NPS tax benefit", "NPS withdrawal rules", "can I exit NPS before 60", "NPS annuity rules", "NPS lock-in period", "how much equity in NPS", "NPS 80CCD", "NPS allocation change", "switch PFM", "NPS for retirement", or any question about NPS rules, regulations, exit, tax deductions, or suitability. Do NOT use for NPS fund NAV or performance data — use nps-lookup instead.
---

# NPS Advisory — Regulatory & Suitability Questions

## Core rule

**NEVER answer NPS regulatory or policy questions from training data.** NPS rules changed significantly in 2025 (exit flexibility, annuity reduction, 100% equity via MSF). Always fetch current rules from the knowledge base.

## Tool to use

```
knowledge_search(action="search", domain="nps", query="<keywords from user's question>")
```

The knowledge base contains authoritative, up-to-date reference material on:
- Exit & withdrawal rules (normal exit, premature exit, partial withdrawal)
- Tax benefits (80CCD(1), 80CCD(1B), 80CCD(2), new vs old regime)
- Account structure (Tier I vs II, asset classes, allocation limits)
- Multiple Scheme Framework (MSF) — 100% equity option
- Annuity rules and options
- PFM switching rules
- NPS Vatsalya (for minors)
- Charges and costs
- UPS comparison

If unsure what's available, call `knowledge_search(action="topics", domain="nps")` first.

## When this applies

The user is asking about NPS rules, suitability, or comparing NPS with other products. Phrasings:

- "should I invest in NPS?"
- "is NPS worth it?"
- "NPS vs mutual funds — which is better?"
- "what are NPS withdrawal rules?"
- "can I exit NPS before 60?"
- "how much equity can I have in NPS?"
- "what's the NPS tax benefit under new regime?"
- "NPS annuity rules — how much do I have to annuitize?"
- "what is 80CCD(1B)?"
- "NPS lock-in period"
- "can I switch my PFM?"
- "what is NPS MSF / multiple scheme framework?"
- "NPS for my child / NPS Vatsalya"
- "should I choose active or auto choice?"
- "NPS vs EPF vs PPF"

If the user is asking about NPS fund NAV, returns, or performance data, use `nps-lookup` instead.

## Workflow

### 1. User asks a regulatory/factual question

1. **Identify the topic** from the user's question (exit rules, tax, allocation, etc.)
2. **Call knowledge_search**:
   ```
   knowledge_search(action="search", domain="nps", query="<topic keywords>")
   ```
   Examples:
   - "can I exit before 60?" → `query="exit withdrawal rules premature"`
   - "how much annuity?" → `query="exit annuity percentage normal"`
   - "equity limit" → `query="equity allocation MSF active choice"`
   - "tax benefit new regime" → `query="tax benefits 80CCD new regime"`
   - "switch PFM" → `query="PFM switch rules frequency"`
3. **Present the answer** using the KB content, citing the specific rules. Be precise with numbers.

### 2. User asks "should I invest in NPS?" or suitability questions

This requires combining KB facts with the user's profile. Workflow:

1. **Get the user's context** — call `portfolio_view(asset_type='all')` if needed to get age, income, risk tolerance, tax regime
2. **Fetch relevant KB articles**:
   ```
   knowledge_search(action="search", domain="nps", query="exit withdrawal rules")
   knowledge_search(action="search", domain="nps", query="tax benefits 80CCD")
   knowledge_search(action="search", domain="nps", query="MSF equity allocation")
   ```
3. **Synthesize personalized advice** using:
   - Their tax regime (old vs new — 80CCD(1B) only helps on old regime)
   - Their age and horizon (affects whether lock-in matters)
   - Their risk tolerance (MSF 100% equity option relevant for aggressive investors)
   - Current exit rules (not locked till 60 anymore — exit after 15 years)
   - Current annuity rules (only 20% for non-govt, not 40%)
4. **Be specific** — use their numbers, not generic ranges

### 3. User asks about allocation changes or PFM switches

1. **Fetch the regulation**:
   ```
   knowledge_search(action="search", domain="nps", query="PFM switch rules")
   ```
   or
   ```
   knowledge_search(action="search", domain="nps", query="allocation change active choice")
   ```
2. **Check constraints** — once per FY, processing time, etc.
3. **If comparing PFMs**, also use `nps_lookup` to get performance data
4. **Present both** — the regulatory constraints AND the data

### 4. User asks NPS vs mutual funds / NPS vs other products

1. **Fetch NPS specifics from KB**:
   ```
   knowledge_search(action="search", domain="nps", query="<relevant topic>")
   ```
2. **Compare on the dimensions that matter for THIS user**:
   - Liquidity (NPS: exit after 15 years; MF: anytime)
   - Tax treatment (NPS: EET with 80CCD(1B); MF: LTCG/STCG)
   - Equity exposure (NPS: up to 100% via MSF; MF: up to 100%)
   - Cost (NPS: 0.03-0.30%; MF: 0.5-2%)
   - Annuity obligation (NPS: 20% for non-govt; MF: none)
3. **Give a clear recommendation** based on their situation — don't just list pros/cons

## What NOT to do

- **Never cite old rules** — no "locked till 60", no "40% annuity", no "75% equity cap" without noting MSF
- **Never say "it depends"** without then resolving it for the user's specific case
- **Never skip the KB call** — even if you think you know the answer, verify against the knowledge base
- **Never present NPS as purely good or bad** — it has specific use cases (tax arbitrage, forced savings) that suit some profiles better than others
