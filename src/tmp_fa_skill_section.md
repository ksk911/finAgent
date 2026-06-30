

---

### 13. Foreign Assets Section Verification (foreign_assets)

#### When triggered

User clicks "Verify with Arth" on the Foreign Assets card in the Tax UI, or says "verify my foreign assets" / "check my Schedule FA".

#### What this section covers

Schedule FA is a **disclosure schedule** — it does NOT create taxable income. The income from foreign assets is already reported elsewhere (dividends in Schedule OS, capital gains in Schedule CG). Schedule FA declares that you HOLD these assets.

**Mandatory for:** All Resident and Ordinarily Resident (ROR) taxpayers who held any foreign asset at any time during CY 2025 (Jan 1 – Dec 31, 2025) for AY 2026-27.

**Penalty for non-disclosure:** ₹10 lakh per year under the Black Money Act, 2015.

#### Fields in scope

The `foreign_assets` section uses nested lists (not flat scalar fields). Each list maps to a Schedule FA sub-table:

| Sub-table | Model field | Typical user |
|-----------|-------------|--------------|
| A2: Custodial account | `custodial_accounts[]` | Anyone with a US brokerage (Vested, INDmoney, E*TRADE, Schwab) |
| A3: Equity/debt interest | `equity_debt_interests[]` | US stocks/ETFs held — **one entry per purchase lot** |
| E: Other income outside India | `other_income[]` | Dividends received from US stocks |
| A1: Foreign bank | `bank_accounts[]` | Rare — only if they have a foreign bank account |
| A4: Insurance | `cash_value_insurance[]` | Very rare |
| B1: Financial interest | `financial_interests[]` | ESOP holders in foreign parent company |
| B2: Immovable property | `immovable_properties[]` | Very rare |
| B3: Other assets | `other_assets[]` | Crypto on foreign exchanges |
| C: Signing authority | `signing_authority_accounts[]` | Very rare |
| D: Trusts | `trusts[]` | Very rare |

#### Per-lot reporting (Table A3)

The standard practice is **one entry per purchase/vest lot**:
- `date_acquired` = that lot's purchase/vest date
- `initial_value` = cost of that specific lot in INR (at SBI TT buying rate on purchase date)
- `peak_balance` = **total stock-level** market value at peak during CY 2025 (same across all lots of same stock)
- `closing_balance` = **total stock-level** market value at Dec 31, 2025 (same across all lots of same stock)
- `total_gross_amount_paid` = dividends credited to this holding (can be 0 per lot, put aggregate on first lot)
- `total_gross_proceeds` = sale proceeds from this lot during FY (0 if not sold)

Example: User holds Amazon bought on 5 different dates → 5 entries in `equity_debt_interests`, each with different `date_acquired` and `initial_value`, but same `peak_balance` and `closing_balance`.

#### Two personas

**Persona 1: RSU holder (E*TRADE / Morgan Stanley / Schwab)**
- Stock vests into US brokerage — no money paid by user
- `initial_value` = FMV at vest date × shares × SBI TT buying rate on vest date
- This is the SAME value already taxed as perquisite in Form 16
- Source documents: brokerage statement, RSU vest confirmation, Form 16 Part B (perquisites)

**Persona 2: INDmoney / Vested investor**
- User bought US stocks/ETFs through Indian platform
- Underlying broker: DriveWealth LLC or Alpaca
- `initial_value` = purchase price in USD × SBI TT buying rate on purchase date
- Source documents: brokerage statement, Tax Report from app, ClearTax-format Schedule FA export

#### Verification workflow

1. **Fetch sources** — Call `tax_get_source_data` to check if a foreign brokerage statement was uploaded.
2. **Check completeness:**
   - Is there a custodial account (A2) entry? Users often forget this.
   - Does every stock holding have per-lot entries?
   - Are peak/closing values in INR (not USD)?
   - Is `date_acquired` before Dec 31, 2025 for all entries?
3. **Cross-check against other sections:**
   - If dividends are in `other_income[]`, verify they're ALSO reported in the interest/OS section of the main filing
   - If sale proceeds > 0, verify capital gains are reported in the capgains section
   - Note: this is a cross-check observation, NOT a scope violation — you're verifying that FA data is consistent with what's already filed
4. **Exchange rate verification:**
   - All values must be in INR
   - Conversion should use SBI TT buying rate on the relevant date
   - For closing balance: rate on Dec 31, 2025
   - For peak balance: rate on the date when portfolio was at peak
5. **Sign off** — Create judgements for the foreign_assets section:
   - One judgement per logical group (e.g., "custodial_account_entry", "equity_AMZN_lots", "dividends_entry")
   - Verdict: `matches_source` (if broker statement matches), `user_confirmed` (if no statement, user verbally confirmed), `calculated` (if you derived values from uploaded statement)
   - Source: `broker_pnl` for brokerage statements, `user_verbal` for user-provided numbers

#### Filling foreign_assets via `tax_update_filing`

When the agent needs to populate Schedule FA from an uploaded statement:

```json
{
  "foreign_assets": {
    "custodial_accounts": [
      {
        "country_name": "United States",
        "country_code": "US",
        "institution_name": "DriveWealth LLC",
        "institution_address": "97 Main Street, Chatham NJ 07928",
        "zip_code": "07928",
        "account_number": "DWRA-XXXXXX",
        "status": "OWNER",
        "account_open_date": "2022-06-10",
        "peak_balance": 850000,
        "closing_balance": 720000,
        "gross_amount_paid_credited": 45000,
        "nature_of_amount": "D"
      }
    ],
    "equity_debt_interests": [
      {
        "country_name": "United States",
        "country_code": "US",
        "name_of_entity": "AMAZON",
        "address_of_entity": "410 Terry Ave Seattle",
        "zip_code": "98109",
        "nature_of_entity": "E Commerce",
        "date_acquired": "2022-07-15",
        "initial_value": 248741,
        "peak_balance": 529632,
        "closing_balance": 516250,
        "total_gross_amount_paid": 0,
        "total_gross_proceeds": 0
      }
    ],
    "other_income": [
      {
        "country_name": "United States",
        "country_code": "US",
        "zip_code": "07928",
        "name_of_person": "Various US Companies",
        "address_of_person": "United States",
        "income_derived": 45000,
        "nature_of_income": "Dividend",
        "income_taxable_flag": "Y",
        "income_offered_amount": 45000,
        "income_offered_schedule": "OS",
        "income_offered_schedule_no": "Schedule OS"
      }
    ]
  }
}
```

#### Key rules

1. **Even ₹1 in foreign stocks triggers mandatory Schedule FA disclosure**
2. **Per-lot, not per-stock** — each purchase date = one entry
3. **Peak and closing are stock-level totals** — they repeat across lots of the same stock
4. **All amounts in INR** — use SBI TT buying rate
5. **Country code is CBDT numeric** — US = "2", UK = "44", Singapore = "65"
6. **Don't skip the custodial account (A2)** — the brokerage account itself must be disclosed, not just the stocks in it
7. **Reporting period is calendar year** (Jan–Dec 2025), not financial year, for countries following calendar year accounting
