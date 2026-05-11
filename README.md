<p align="center">
  <h1 align="center">Arth</h1>
  <p align="center"><strong>Your money, your agent, your rules.</strong></p>
  <p align="center">
    <a href="https://askarth.com">Try it Now</a> · <a href="#-quick-start">Local Setup</a> · <a href="./ARCHITECTURE.md">Architecture</a> · <a href="./ROADMAP.md">Roadmap</a>
  </p>
  <p align="center">
    <img src="https://img.shields.io/badge/python-3.11+-blue" alt="Python 3.11+">
    <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT License">
    <img src="https://img.shields.io/badge/status-live-brightgreen" alt="Live">
  </p>
</p>

---

An open-source AI financial agent that works exclusively for **you**. No commissions, no hidden incentives, no conflicts of interest. You employ the agent — not the other way around.

![Arth — AI financial advisor](screenshots/01-landing-page.png)

## 🚀 Quick Start

**Requirements:** Python 3.11+ and an LLM provider — either a [Gemini API key](https://aistudio.google.com/apikey) (free tier works) or a local CLI (`kiro-cli`, `claude`, or `gemini`).

```bash
git clone https://github.com/Suraj1074/finagent.git
cd finagent
./start.sh
```

That's it. The script creates a virtual environment, installs dependencies, sets up default config, and starts the server at **http://localhost:8000**.

## 📖 User Guide

### First-Time Setup (Onboarding)

When you sign in for the first time, Arth walks you through a 3-step profile setup:

**Step 1 — About You**
- Name, age, occupation, city, marital status
- This helps Arth personalize advice for your life stage and location

**Step 2 — Monthly Money Flow**
- In-hand salary, fixed expenses, EMIs, monthly investments/SIPs
- Arth uses this to compute your savings rate and identify surplus

**Step 3 — Safety Net**
- Term life cover, health insurance cover, risk appetite
- Arth flags insurance gaps and calibrates fund recommendations to your risk tolerance

> Every field is optional — skip anything and update later from the Profile tab.

After onboarding, Arth opens the chat and gives you an initial assessment based on what you shared. From here, the conversation is continuous — Arth remembers everything and builds on it.

### What You Can Do

| Tab | What's there |
|-----|-------------|
| **Overview** | Net worth, asset allocation, cash flow, smart nudges, data gaps |
| **Mutual Funds** | Holdings table, returns (XIRR), NAV charts, benchmark comparison, insights |
| **Goals** | Financial goals with progress tracking, fund allocation per goal |
| **Profile** | Your financial data — income, expenses, insurance, assets |
| **Chat** (sidebar) | Ask anything — Arth reasons over your complete financial picture |

### Chat: What to Ask

Arth understands natural language. Some things you can ask:

- "Give me a summary of my portfolio"
- "Which of my funds has the highest expense ratio?"
- "Should I switch from regular to direct plans?"
- "How did Parag Parikh do during COVID?"
- "Do I need term life insurance? What cover amount?"
- "I have ₹20K surplus monthly — where should it go?"
- "Create a retirement goal — I want to retire at 50"
- "I have a home loan at 8.5%, ₹15K EMI, 18 years left"

Arth also picks up financial data from your messages automatically. If you say "I earn ₹1.5L/month and pay ₹25K rent", it extracts and saves that to your profile without you needing to fill forms.

### Adding Your Data

**Upload your Mutual Fund statement (CAS)**

1. Download your CAS from [CAMS](https://www.camsonline.com/Investors/Statements/Consolidated-Account-Statement) or [KFintech](https://mfs.kfintech.com/investor/) — choose "Detailed" PDF format
2. Click the **Upload** button (📤) in the top bar
3. Enter your PDF password (usually your PAN in uppercase, e.g. `ABCDE1234F`)
4. Within seconds: parsed holdings, live NAV enrichment, portfolio insights, and benchmark comparisons

**Tell Arth about other assets via chat**

- **EPF/PPF** — "My EPF balance is ₹8.2L, PPF is ₹3L"
- **FDs** — "I have a ₹5L FD in SBI at 7.1%"
- **Gold** — "I have 50g in SGBs worth ₹3.8L"
- **ESOP/RSU** — "I have ₹3.3L vested Amazon stock"
- **Real Estate** — "I own a flat in Bangalore worth ₹80L"
- **Loans** — "Car loan: ₹5L principal, ₹15K EMI"
- **NPS** — "NPS balance is ₹3.5L in Tier 1"

Arth saves these to your profile and includes them in your net worth and allocation analysis.

> 💡 Your data stays on your machine (self-hosted) or our server (hosted version). The PDF is parsed locally, stored in SQLite, and only sent to the LLM for analysis — never to third parties.

## The Problem

Every financial app and advisor has a conflict of interest. They recommend products that earn *them* commissions. They show you *their* platform's funds. They can't see your insurance, loans, and investments together — because that would mean admitting their product isn't enough.

**No tool today gives you a single, honest, cross-product view of your finances.**

Your mutual funds don't know about your insurance. Your insurance app doesn't know about your loans. Your tax planner doesn't see any of it. You're left stitching together a financial picture from 5 different apps — each with its own agenda.

## The Solution

Arth is an AI agent that:

- **Sees everything** — Upload any financial document (MF statements, insurance policies, loan agreements, tax forms). Each one joins your complete financial picture.
- **Reasons across products** — "Your ELSS is pointless because EPF already maxes Section 80C." No app today can tell you this because no app sees both.
- **Researches on your behalf** — "Find me health insurance without copay under ₹25K/year that covers my pre-existing conditions." The agent searches the market for *you*, not for commission.
- **Is fully open source** — Every recommendation is auditable. No black-box algorithms deciding what's "best" for you.

## How It Works

```
You: Upload CAMS mutual fund statement
Arth: Parses 6 holdings, enriches with live NAV data, computes XIRR per fund,
      flags 2 regular-plan funds costing you ₹4,200/year in hidden commissions

You: "How did Parag Parikh mutual fund perform during COVID?"
Arth: Fetches full NAV history — fund dropped 28.4% peak-to-trough in March 2020,
      recovered in 5 months. Your SIP bought units at the dip, boosting XIRR by 3.2%.

You: "Create a retirement goal — I want to retire at 50"
Arth: Uses your age (32), expenses (₹55K/mo), and 6% inflation to compute
      target corpus of ₹6.5 Cr. Links your flexi-cap and balanced funds at 60/40.
```

## Architecture

Arth uses a **domain-rich, adapter-thin** architecture:

- **Domain Agents** — Deep expertise per financial product (mutual funds, insurance, loans, tax)
- **Orchestrator** — Routes questions to the right agent(s), combines cross-product reasoning
- **Connectors** — Pluggable data ingestion (CAMS/KFintech PDFs today, APIs tomorrow)

> 📐 Full architecture: [ARCHITECTURE.md](./ARCHITECTURE.md)

## Contributing

See [CONTRIBUTING.md](./CONTRIBUTING.md) for local setup, testing, and PR workflow.

## License

MIT — see [LICENSE](./LICENSE).

---

<p align="center">
  <strong>Try it now:</strong> <a href="https://askarth.com/">captwist.in</a> · <strong>Run locally:</strong> <code>./start.sh</code>
</p>
