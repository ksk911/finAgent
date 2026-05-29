# Mutual Fund Data Sources — India

**Source curated:** May 2026

## Source Categories
1. [Regulatory & Industry Bodies](#1-regulatory--industry-bodies)
2. [Free Data APIs](#2-free-data-apis)
3. [Research & Rating Platforms](#3-research--rating-platforms)
4. [Educational - Zerodha Varsity](#4-educational---zerodha-varsity)
5. [Fund House Direct](#5-fund-house-direct)

---

## 1. Regulatory & Industry Bodies

### AMFI (Association of Mutual Funds in India)

**URL:** https://www.amfiindia.com

**The authoritative source for ALL mutual fund data in India.** AMFI represents all 44 AMCs. Both mfapi.in and mfdata.in pull their data from AMFI - this is the PRIMARY source.

| Data | URL/Endpoint | Notes |
|------|--------------|-------|
| **Daily NAV (ALL schemes)** | /spages/NAVAll.txt | Text file with every scheme's NAV, updated by 11 PM IST |
| **NAV History Download** | /nav-history-download | Download historical NAV by scheme |
| **Scheme Categories** | /modules/NavHistoryTable | Official SEBI categories |
| **Fund House List** | /modules/AMCProfiles | All 44 AMCs with contact info |
| **Industry AUM** | /industry-data | Monthly industry-wide AUM data |
| **AMFI Codes** | Embedded in NAV files | Universal scheme identifier used everywhere |

**Direct NAV file (raw data):**
```
https://www.amfiindia.com/spages/NAVAll.txt
```
Contains: AMFI code, scheme name, NAV, date, fund house for ALL schemes.

**WebSearch with domain restriction (use multiple domains):**
```
WebSearch: "Parag Parikh Flexi Cap expense ratio" allowed_domains: ["amfiindia.com", "valueresearchonline.com", "mfdata.in"]
WebSearch: "large cap fund NAV returns" allowed_domains: ["amfiindia.com", "valueresearchonline.com", "morningstar.in"]
WebSearch: "AMFI code 122639 details" allowed_domains: ["amfiindia.com", "mfdata.in"]
```

Always include multiple trusted domains to get comprehensive results from different angles.

---

### SEBI (Securities and Exchange Board of India)

**URL:** https://www.sebi.gov.in

| What it provides | Key pages |
|------------------|-----------|
| MF Regulations & Circulars | /legal/circulars |
| Scheme Information Documents (SID) | /sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=29 |
| TER/Expense Ratio caps | /legal/circulars (search "TER") |
| Scheme categorization rules | /legal/circulars (Oct 2017 circular) |

**Search Pattern:**
```
site:sebi.gov.in mutual fund circular 2026
site:sebi.gov.in TER expense ratio cap
site:sebi.gov.in scheme categorization norms
```

---

## 2. Free Data APIs

| Service | URL | What it provides | Data freshness | API endpoints | Notes |
|---|---|---|---|---|---|
| **mfapi.in** | https://api.mfapi.in | NAV history, scheme search, basic metadata | Daily (EOD) | `/mf/{amfi_code}`, `/mf/{amfi_code}/latest`, `/mf/search?q={query}` | Free, no auth, wraps AMFI data |
| **mfdata.in** | https://mfdata.in | Scheme metadata, expense ratio, AUM, category info | Daily | `/api/v1/schemes/{amfi_code}` | More metadata than mfapi.in, **use it with websearch as well with site search** |

### mfapi.in Endpoints

```
GET /mf                          # List all schemes
GET /mf/{scheme_code}            # Full NAV history
GET /mf/{scheme_code}/latest     # Current NAV only
GET /mf/search?q={query}         # Search by name
```

### mfdata.in Endpoints

```
GET /api/v1/schemes/{amfi_code}  # Scheme details (name, category, expense ratio, AUM)
```

---

## 3. Research & Rating Platforms

| Platform | URL | What it provides | Data type | Key pages to check |
|---|---|---|---|---|
| **Value Research** | https://www.valueresearchonline.com | Fund ratings, returns analysis, portfolio holdings, peer comparison | Ratings, returns, holdings | /funds/fundSelector, /funds/factsheet/{fund-slug} |
| **Morningstar India** | https://www.morningstar.in | Star ratings, analyst reports, risk metrics, category rankings | Ratings, analytics | /mutualfunds/quicktake |
| **Moneycontrol MF** | https://www.moneycontrol.com/mutual-funds | Returns, NAV trends, comparison tools | Returns, trends | /mutual-funds/best-funds, /mutual-funds/nav/{fund-name} |
| **Groww** | https://groww.in/mutual-funds | Fund screener, returns, expense ratios, SIP calculator | Returns, screener | /mutual-funds/filter, /mutual-funds/{fund-slug} |
| **ET Money** | https://www.etmoney.com/mutual-funds | Fund comparison, tax-saving analysis, SIP tracking | Comparison, tax | /mutual-funds/best-mutual-funds |

---

## 4. Educational - Zerodha Varsity

**Base URL:** https://zerodha.com/varsity

Zerodha Varsity is the gold standard for learning Indian market concepts. Free, accurate, and well-structured.
Use for explaining concepts to users - reliable and beginner-friendly.

### Modules

| Module | URL | Topics Covered |
|--------|-----|----------------|
| **Introduction to Stock Markets** | /module/introduction-to-stock-markets | Basics, terminology, market structure |
| **Technical Analysis** | /module/technical-analysis | Charts, indicators, patterns |
| **Fundamental Analysis** | /module/fundamental-analysis | Financial statements, ratios, valuation |
| **Futures Trading** | /module/futures-trading | F&O basics, margins, strategies |
| **Options Theory** | /module/option-theory | Options pricing, Greeks, strategies |
| **Option Strategies** | /module/option-strategies | Spreads, straddles, hedging |
| **Markets and Taxation** | /module/markets-and-taxation | STCG, LTCG, ITR filing, audit |
| **Currency and Commodity** | /module/currency-and-commodity-markets | Forex, MCX, hedging |
| **Risk Management** | /module/risk-management-futures-trading | Position sizing, stop loss |
| **Trading Systems** | /module/trading-systems | Backtesting, algo basics |
| **Personal Finance** | /module/personalfinance | Goal planning, insurance, MF basics |
| **Innerworth** | /module/innerworth | Trading psychology, discipline |

### Key Chapters for MF/Investment

| Topic | Direct Link |
|-------|-------------|
| Mutual Fund Basics | /chapter/introduction-to-mutual-funds |
| MF Categories | /chapter/mutual-fund-categories |
| Direct vs Regular | /chapter/direct-vs-regular-plans |
| SIP & Lumpsum | /chapter/sip-and-lumpsum |
| Taxation on MF | /chapter/taxation-on-mutual-funds |
| LTCG & STCG | /chapter/equity-taxation |
| Goal-based Investing | /chapter/goal-based-investing |
| Emergency Fund | /chapter/emergency-fund |
| Insurance Basics | /chapter/insurance |

### Search Pattern

When searching for specific topics, use site-restricted search:

```
site:zerodha.com/varsity tax on mutual funds
site:zerodha.com/varsity ELSS lock-in
site:zerodha.com/varsity SIP vs lumpsum
site:zerodha.com/varsity LTCG exemption
```

This ensures results come only from Varsity's verified content.

---

## 5. Fund House Direct (Top AMCs)

| Fund House | URL | What it provides | Key pages |
|---|---|---|---|
| **SBI Mutual Fund** | https://www.sbimf.com | NAV, factsheets, portfolio disclosure | /nav-history, /portfolio-disclosure |
| **HDFC Mutual Fund** | https://www.hdfcfund.com | NAV, SID, portfolio holdings | /nav, /our-funds |
| **ICICI Prudential MF** | https://www.icicipruamc.com | NAV, factsheets, monthly portfolios | /mutual-fund/nav, /mutual-fund/monthly-portfolio |
| **Nippon India MF** | https://mf.nipponindiaim.com | NAV, scheme documents | /InvestorServices/NAV |
| **Kotak Mahindra MF** | https://www.kotakmf.com | NAV, portfolios, factsheets | /nav, /portfolio-disclosure |
| **Axis Mutual Fund** | https://www.axismf.com | NAV, factsheets | /nav, /fact-sheets |
| **Mirae Asset MF** | https://www.miraeassetmf.co.in | NAV, portfolios | /nav-history |
| **Parag Parikh MF** | https://amc.ppfas.com | NAV, factsheets, CIO letters | /schemes/parag-parikh-flexi-cap-fund |
| **UTI Mutual Fund** | https://www.utimf.com | NAV, scheme documents | /forms-and-downloads/nav |
| **Aditya Birla Sun Life MF** | https://mutualfund.adityabirlacapital.com | NAV, factsheets | /our-funds/nav |

---

## Data Freshness Guide

| Data Type | Update Frequency | Best Source |
|---|---|---|
| **NAV** | Daily (by 11 PM IST) | mfapi.in, AMFI |
| **Expense Ratio** | Monthly | mfdata.in, factsheets |
| **Portfolio Holdings** | Monthly (with 1-month lag) | Fund house websites |
| **Returns** | Daily (calculated from NAV) | Value Research, mfapi.in |
| **Ratings** | Quarterly | Value Research, Morningstar |
| **AUM** | Monthly | mfdata.in, AMFI |

---

## Common AMFI Codes (Reference)

| Fund Name | AMFI Code |
|---|---|
| Parag Parikh Flexi Cap Fund - Direct Growth | 122639 |
| HDFC Flexi Cap Fund - Direct Growth | 118989 |
| SBI Small Cap Fund - Direct Growth | 125497 |
| Axis Bluechip Fund - Direct Growth | 120503 |
| UTI Nifty 50 Index Fund - Direct Growth | 120716 |
| Mirae Asset Large Cap Fund - Direct Growth | 118834 |
| ICICI Pru Technology Fund - Direct Growth | 120594 |
| Kotak Emerging Equity Fund - Direct Growth | 118236 |

---

## Usage Notes

1. **Prefer APIs over scraping** - mfapi.in and mfdata.in are reliable and free
2. **AMFI code is the key** - All systems use AMFI scheme codes as primary identifier
3. **Direct vs Regular** - Always check if user wants Direct or Regular plan (different AMFI codes)
4. **Growth vs IDCW** - Verify Growth or IDCW (dividend) option
5. **Rate limits** - mfapi.in has soft rate limits; don't hammer the API
