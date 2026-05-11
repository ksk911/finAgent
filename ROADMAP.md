# Roadmap

> **Arth** — AI financial advisor for salaried professionals.
> Live at [captwist.in](https://captwist.in) · Beta at [beta.captwist.in](https://beta.captwist.in)
> Last updated: May 11, 2026
>
> Python package: `finagent` · Public brand: **Arth**

---

## ✅ Phase 1 — MF Agent + Portfolio Tracker (COMPLETE)

### Core MF Pipeline
- [x] CAMS/KFintech PDF parsing via casparser
- [x] AMFI NAV enrichment (live NAV, metadata, category, AUM)
- [x] Portfolio dashboard with holdings, allocation, growth chart
- [x] Per-fund and portfolio XIRR returns
- [x] Benchmark comparison (Nifty 50, Midcap, Smallcap, Gold, Debt)
- [x] NAV history engine (CAGR, rolling returns, drawdown, SIP simulation)
- [x] Fund peer comparison via category lookup
- [x] 10 AI-generated insights (what's working + worth a look)

### AI Chat + Orchestrator
- [x] Intent classifier → deterministic routing
- [x] MF domain agent (analyze + research modes)
- [x] Streaming chat with portfolio context
- [x] Action system (12 registered actions: fund_performance, fund_risk, fund_sip_simulate, fund_stress_test, get_fund_details, generate_snapshot, create_goal, update_goal, link_asset_to_goal, collect_profile_data, search_term_insurance)
- [x] Action results fed back to LLM for natural responses

### Onboarding + Profile
- [x] Conversational onboarding agent (LLM-based extraction)
- [x] UserProfile model (income, expenses, insurance, loans, tax)
- [x] Multi-asset extraction: MF SIPs, FDs, Gold, Real Estate, ESOP/RSU, EPF/PPF, NPS
- [x] Unified asset layer with source tracking (declared vs CAS-parsed)
- [x] Financial snapshot generation

### Goal-Based Planning
- [x] Goal data model + SQLite CRUD
- [x] 8 templates: retirement, house, education, car, marriage, emergency, travel, custom
- [x] Progress tracking with projection math (SIP detection, on-track analysis)
- [x] Fund allocation percentages per goal with over-allocation validation
- [x] Goals tab UI with template picker + edit

### Overview Dashboard
- [x] Net worth aggregation across all asset classes
- [x] Asset allocation vs ideal (age + risk based)
- [x] Cash flow analysis with surplus projections
- [x] Smart nudges (emergency fund, idle surplus, insurance gaps, stale data)
- [x] Data gap detection
- [x] Context-aware action prompts per section

### Infrastructure
- [x] Google Sign-In + per-user data isolation
- [x] CI/CD: GitHub Actions auto-deploy dev → beta.captwist.in
- [x] DEV_MODE for autonomous testing (magic cookie auth)
- [x] Demo portfolio for unauthenticated visitors
- [x] Gemini API provider (cloud deployment)
- [x] Kiro CLI + Gemini CLI providers (local dev)
- [x] Waitlist gate + invite codes
- [x] Responsive UI (desktop + mobile)
- [x] Google Analytics
- [x] Reddit Response Tool (analyze threads, draft replies)

---

## 🔜 Phase 2 — Unified Investment Tracker ([#12](https://github.com/Suraj1074/finagent/issues/12))

> **Goal:** See ALL investments in one place. Cross-asset reasoning.

### EPF/VPF ([#13](https://github.com/Suraj1074/finagent/issues/13))
- [x] Manual entry via onboarding chat (epf_balance, ppf_balance, contributions)
- [ ] EPFO passbook PDF parser (auto-extract)
- [ ] Interest tracking + projection

### NPS ([#14](https://github.com/Suraj1074/finagent/issues/14))
- [x] Manual entry via onboarding chat (nps_balance, contribution)
- [ ] CRA statement parser
- [ ] Tier I/II allocation tracking
- [ ] NPS insights (asset mix, returns)

### Stocks ([#15](https://github.com/Suraj1074/finagent/issues/15))
- [ ] Broker holdings import (Zerodha, Angel One)
- [ ] Manual stock entry
- [ ] Stock-level returns tracking

### ESOP/RSU ([#16](https://github.com/Suraj1074/finagent/issues/16))
- [x] Manual input via onboarding (company, vested, unvested, next vesting)
- [ ] Vesting schedule visualization
- [ ] Tax event projections (STCG/LTCG on exercise)

### Real Estate ([#18](https://github.com/Suraj1074/finagent/issues/18))
- [x] Manual entry via onboarding (type, location, value, rental income)
- [ ] Loan netting (asset value minus outstanding)
- [ ] EMI vs prepayment analysis

### Gold ([#19](https://github.com/Suraj1074/finagent/issues/19))
- [x] Manual entry via onboarding (physical, SGB, digital, ETF)
- [ ] Auto-pricing from market data
- [ ] Gold allocation insights

### Cross-Asset Insights ([#17](https://github.com/Suraj1074/finagent/issues/17))
- [x] Unified net worth dashboard (all asset types aggregated)
- [x] Asset allocation analysis across categories
- [ ] Cross-product reasoning ("Your ELSS is redundant — EPF maxes 80C")
- [ ] Tax optimization across instruments
- [ ] Insurance gap analysis with recommendations

---

## 📋 Phase 3 — Deep Domain Agents

### Insurance Agent
- [x] Term insurance search action (plan comparison from static data)
- [ ] Health insurance comparison
- [ ] Policy document parser (exclusions, sub-limits, waiting periods)
- [ ] Insurance adequacy calculator

### Loan Agent
- [ ] EMI vs prepayment optimizer
- [ ] Loan consolidation analysis
- [ ] Interest rate comparison

### Tax Agent
- [ ] Section 80C/80D utilization tracker
- [ ] Old vs New regime comparison
- [ ] LTCG/STCG computation from transaction history
- [ ] Tax harvesting opportunities

---

## 📋 Phase 4 — Scale + Connectors

### Auto-Import Connectors
- [ ] NSDL CAS PDF routing fix ([#6](https://github.com/Suraj1074/finagent/issues/6))
- [ ] Zerodha Kite Connect API
- [ ] Angel One SmartAPI
- [ ] EPFO passbook PDF
- [ ] NPS CRA statement

### Platform
- [ ] Multi-user scaling (PostgreSQL migration path)
- [ ] Mobile app (React Native or PWA)
- [ ] Streaming responses in chat
- [ ] Knowledge graph (NetworkX → cross-product relationships)

---

## 🐛 Open Bugs
- [ ] NSDL CAS PDF routing bug ([#6](https://github.com/Suraj1074/finagent/issues/6))
- [ ] Financial terminology Q&A gaps ([#3](https://github.com/Suraj1074/finagent/issues/3))

---

## 📊 Growth Targets
- 100 GitHub stars
- 50 registered users
- 10 repeat users (weekly active)
