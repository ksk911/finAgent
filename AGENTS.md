# AGENTS.md — Arth Project Guide

> This file is for AI agents working on this repo. Read this first.
>
> **Naming:** Public brand is **Arth**. Python package is `finagent`. Domain: askarth.com.

## Repo Layout

```
arth (finagent)/
├── src/              # Product code (Python + FastAPI)
│   ├── finagent/     # Main package
│   │   ├── llm/      # LLM provider abstraction (CLI-first)
│   │   ├── models/   # Dataclasses (FinancialSummary, MFHolding, etc.)
│   │   ├── agents/   # Domain agents (MF, Insurance, Loan)
│   │   ├── connectors/ # PDF parsers + data ingestion
│   │   ├── orchestrator/ # Intent routing + cross-domain reasoning
│   │   ├── storage/  # SQLite per-user storage
│   │   └── api/      # FastAPI endpoints
│   ├── ui/           # Chat + upload web UI
│   └── tests/        # Test suite
├── website/          # Landing page (GitHub Pages) — DO NOT mix with src/
├── research/         # User research, Reddit analysis — reference only
├── marketing/        # Content posts — reference only
└── docs/             # Internal docs (persona reviews, etc.)
```

## Key Documents

| Document | Purpose |
|----------|---------|
| `ARCHITECTURE.md` | System design — domain-rich adapter-thin pattern, routing, data models |
| `DESIGN_PLAN.md` | Implementation plan — LLM strategy, build order, success criteria |
| `ROADMAP.md` | 4-phase timeline with weekly targets |
| `README.md` | User-facing: what is Arth + quick start |
| `agent/README.md` | Agent definition layout — soul / steering / skills |

## Agent Configuration

> **The runtime agent is defined entirely under `agent/`. The installer is plumbing only — never put instructions, prompts, or tool config in `scripts/install_arth_agent.py`.**

`scripts/install_arth_agent.py` reads from `agent/<name>/`, applies install-time substitutions for paths, and writes the result to `~/.kiro/agents/<name>.json`. It carries no agent content. Editing it to add instructions, change the model, or modify the trusted domain list is the wrong layer.

### Where to put each kind of change

| Change | Where it goes | Loaded |
|--------|---------------|--------|
| Identity, formatting rules, hard guardrails | `agent/<name>/soul.md` | Always (sent as `prompt`) |
| Persistent product knowledge / conventions | `agent/<name>/steering/<topic>.md` | Always (`file://` resource) |
| Per-intent workflow (recommend funds, analyze a holding) | `agent/<name>/skills/<skill-name>/SKILL.md` | On description match (`skill://` resource) |
| Model name, MCP server, tools list, trusted web_fetch domains | `agent/<name>/agent.json` | Structural template |
| Path-resolution logic, idempotent write | `scripts/install_arth_agent.py` | Pure plumbing — rarely changes |

### Layout

```
agent/
├── arth/                       # production (installed on prod)
│   ├── agent.json              # template; sentinels resolved at install
│   ├── soul.md                 # identity + style + guardrails
│   ├── steering/               # always-loaded markdown
│   └── skills/<name>/SKILL.md  # YAML frontmatter + body, loaded on demand
└── arth-test/                  # beta (installed on beta) — same shape
```

The two trees are intentionally separate. Beta runs `arth-test`; prod runs `arth`. Test changes on beta first, then mirror to `arth/`.

### Installer contract

```bash
python scripts/install_arth_agent.py arth         # → ~/.kiro/agents/arth.json
python scripts/install_arth_agent.py arth-test    # → ~/.kiro/agents/arth-test.json
```

Idempotent. Reads `agent/<name>/agent.json` as a template, substitutes:

| Sentinel | Resolved to |
|----------|-------------|
| `__FROM_FILE__` | Contents of `agent/<name>/soul.md` |
| `__PYTHON_PATH__` | Absolute path to the Python interpreter |
| `__DB_PATH__` | Absolute path to the local SQLite DB |
| `__AGENT_DIR__` | Absolute path to `agent/<name>/` |

Then writes to `~/.kiro/agents/<name>.json` only if the content changed.

### Workflow for changing the agent

1. **Decide which layer** — soul, steering, skill, or agent.json (see table above). If unsure, default to steering for product conventions and a skill for an intent-specific workflow.
2. **Edit the source file under `agent/<name>/`.** Always pick the `arth-test/` tree first when shipping to beta.
3. **Run the installer** to refresh the home file:
   ```bash
   python scripts/install_arth_agent.py arth-test
   ```
4. **Verify locally** with a probe or a real chat turn. Skill bodies load via the `read` tool when their description matches the user's request.
5. **Commit and push to `dev`** to deploy on beta. Mirror to `agent/arth/` only after beta validation.

### What does NOT go in the installer

- Prompt strings, instructions, soul content
- Tool routing rules, response style guidance
- Trusted domain lists for `web_fetch` (those live in `agent/<name>/agent.json`)
- Skill or steering content
- Hardcoded MCP server env values that vary per deploy (those come from `.env`)

If you find yourself adding any of these to `scripts/install_arth_agent.py`, stop and put it in `agent/<name>/` instead. The installer should be a small, boring script.

## Architecture Decisions (Do Not Revisit)

- **Deterministic routing** — intent classifier → route to agent. No LLM tool-picking.
- **Rich domain models** — each domain has its own dataclasses. No flat schemas.
- **Thin cross-domain adapter** — `FinancialSummary` is the only type the orchestrator sees.
- **No agent frameworks** — no LangChain, CrewAI, AutoGen. Custom routing is simpler.
- **CLI-first LLM** — `KiroCLIProvider` via `asyncio.create_subprocess_exec`. Gemini API for cloud.
- **Local-first** — SQLite per deployment, data stays on our VM or user's machine.
- **Global architecture** — India beachhead, but code is market-agnostic. Multi-currency, pluggable connectors.

## Coding Conventions

- Python 3.11+, type hints everywhere
- `dataclasses` for models, `ABC` for interfaces
- `async/await` throughout — FastAPI is async
- Dependency flow: `api → orchestrator → agents → {models, llm}` ← `connectors → models`
- No circular imports — models and llm are leaf modules

## How to Run

```bash
./start.sh          # One-command: venv + deps + launch
```

## Testing

**Always use the `src/.venv` Python environment for running tests. Never use the system Python.**

```bash
cd src

.venv/bin/pytest tests/goals/                     # Run tests for a specific module
.venv/bin/pytest tests/goals/test_suggestions.py  # Run a single test file
.venv/bin/pytest tests/goals/test_suggestions.py::test_name  # Run a single test
.venv/bin/pytest -v tests/api/test_goals.py       # Verbose output for a specific file
.venv/bin/pytest -m e2e tests/specific/           # E2E tests scoped to a directory
```

**Rules:**
- **Always run selective tests** — target the specific file or directory relevant to your change. Do NOT run `pytest` or `pytest tests/` without a path filter.
- **Always use `src/.venv`** — invoke pytest as `.venv/bin/pytest` from the `src/` directory. Never use a bare `pytest` command or the system Python.
- Unit tests don't need an LLM — they mock or skip LLM calls.
- E2E tests call a real LLM (kiro-cli or gemini) and take ~60-90s. Only run them when explicitly testing LLM behavior.

## Current Sprint

- **Phase 2** — Unified Investment Tracker + Cross-Asset Reasoning
- Phase 1 (MF agent + portfolio tracker + goals + onboarding) is COMPLETE and deployed
- Focus: Cross-product reasoning, insurance adequacy, tax optimization
- See `ROADMAP.md` for full status, `DESIGN_PLAN.md` Section 8 for priorities

## Development & Testing

### Environments

| Environment | URL | Branch | Auth |
|-------------|-----|--------|------|
| **Prod** | https://askarth.com | `main` | Google OAuth required |
| **Beta** | https://beta.askarth.com | `dev` | `DEV_MODE=1` — magic cookie for test user, Google OAuth for real users |

### Build → Test → Deploy Workflow

> **⚠️ A feature is NOT complete until it is tested and verified on beta.askarth.com.**
> Testing on beta is the agent's responsibility. Do not report a feature as done without confirming it works on beta.

```bash
# 1. Work on dev branch
git checkout dev

# 2. Make changes, run selective tests for the files you changed
cd src && .venv/bin/pytest tests/<relevant_module>/

# 3. Commit (GPG keyring may not persist — use unsigned commits on dev)
git -c commit.gpgsign=false commit -m "feat: description"

# 4. Push to dev → GitHub Actions auto-deploys to beta (~60s)
git push origin dev

# 5. Seed test data on beta (one-time, persists across deploys)
curl -b "session=arth-dev" -X POST https://beta.askarth.com/dev/seed

# 6. Verify
curl -b "session=arth-dev" https://beta.askarth.com/auth/me          # → Dev User
curl -b "session=arth-dev" https://beta.askarth.com/holdings          # → 6 sample holdings
curl -b "session=arth-dev" https://beta.askarth.com/insights          # → portfolio insights
curl -b "session=arth-dev" https://beta.askarth.com/goals             # → user goals

# 7. Reset dev data if needed
curl -b "session=arth-dev" -X POST https://beta.askarth.com/dev/reset
```

### DEV_MODE Details

Set via `DEV_MODE=1` environment variable in the beta systemd service.

- **Auth uses a magic cookie:** `session=arth-dev` → authenticates as Dev User
- Without the cookie, normal Google OAuth flow applies (real users can sign in on beta)
- `require_auth` and `_get_user_id` check cookie: `arth-dev` → dev user, real token → real user, none → 401
- `POST /dev/seed` — copies demo portfolio (6 MF holdings) to dev user
- `POST /dev/reset` — clears dev user data (holdings + goals)
- Both `/dev/*` endpoints return 404 when `DEV_MODE` is off (safe for prod)
- **All agent curl commands must include:** `-b "session=arth-dev"`

### CI/CD

- **Trigger**: Push to `dev` branch
- **Workflow**: `.github/workflows/deploy-beta.yml`
- **Script**: `scripts/update-beta.sh` (runs on Azure VM via SSH)
- **Secrets required**: `BETA_HOST`, `BETA_USER`, `BETA_SSH_KEY`

### Branch Protection

- `main` branch requires PRs + GPG-signed commits
- `dev` branch has no restrictions — direct push OK
- Merge to main: create PR from dev, ensure GPG signing

## Adding a Blog from Marketing Repo

Blog drafts live in the external marketing repo (`arth-marketing/content/seo/<slug>/draft.md`). Articles are stored as **markdown files with YAML frontmatter** in `src/ui/data/blogs/`.

### 1. Create markdown file

Create `src/ui/data/blogs/{code}.md` where `{code}` is a 5-char identifier (e.g. `rd2dm`):

```markdown
---
title: "How to Switch from Regular to Direct Mutual Fund (2026 Guide)"
slug: switch-regular-to-direct-mutual-fund
code: rd2dm
meta_description: "One-line SEO description, ~155 chars max."
image: /static/img/blog/switch-regular-to-direct/01-compounding-cost-gap.png
read_time: "9 min read"
published: "2026-05-18"
status: published
faqs:
  - ["Question text?", "Answer text."]
  - ["Another question?", "Another answer."]
---

Opening paragraph of the article...

## First Section

Content in standard markdown — headings, tables, lists, images, links all work.

![Alt text for chart](/static/img/blog/switch-regular-to-direct/01-chart.png)
```

**Frontmatter fields:**
- `title` — H1 heading + OG title (keep under 70 chars for SERP)
- `slug` — URL path segment, article renders at `/blogs/{code}/{slug}`
- `code` — 5-char identifier, must match filename
- `meta_description` — SEO description, max 155 chars
- `image` — Hero image (Unsplash URL or `/static/img/blog/{slug}/...`)
- `read_time` — Displayed in article metadata
- `published` — ISO date `YYYY-MM-DD` (controls sort order)
- `status` — `published` or `draft` (only published articles appear)
- `faqs` — Optional `[question, answer]` pairs → generates FAQ JSON-LD schema

### 2. Copy the markdown body from marketing repo

Copy the draft content, stripping the `# Title` heading and `**Last updated:**` line (frontmatter handles those). Fix image paths: replace `(charts/` with `(/static/img/blog/<slug>/`.

### 3. Copy chart images

```bash
mkdir -p src/ui/static/img/blog/<slug>/
cp /path/to/arth-marketing/content/seo/<slug>/charts/*.png \
   src/ui/static/img/blog/<slug>/
```

### 4. SEO checklist

- [x] `meta_description` set (155 chars, includes primary keyword)
- [x] `faqs` array populated (if article has FAQ section)
- [x] Canonical URL auto-generated → `https://askarth.com/blogs/{code}/{slug}`
- [x] H1 rendered from `title` field in template
- [x] OG/Twitter meta tags auto-populated

### 5. Ordering

The `/api/blogs` endpoint returns published articles sorted by `published` date descending. The newest article is featured (large card) on the blog index page.

### 6. Verify

After adding, restart the server and check:
- Blog index: `http://localhost:8000/blogs` (new article should be featured)
- Article page: `http://localhost:8000/blogs/{code}/{slug}`
- View source: confirm `<link rel="canonical">`, `<meta name="description">`, and FAQ JSON-LD are present

### Content architecture

```
src/ui/data/
├── blogs/           # Blog articles (markdown + YAML frontmatter)
│   ├── s1p26.md
│   ├── dvrmf.md
│   └── ...
└── scenarios/       # Scenario articles (same format, served at /scenarios/{slug})
    └── nps-001.md
```

Both use the unified parser (`finagent/content/parser.py`). The parser extracts YAML frontmatter, converts markdown to HTML, and handles `<div class="arth-chat">` blocks as styled chat embeds.

## Human Evaluation (Response Quality Tracking)

Human evaluations let testers rate Arth's responses per-segment directly in the chat UI. This is gated to beta only (`DEV_MODE=1`).

### How to Submit Feedback

1. Chat with Arth on **beta.askarth.com** (logged in via dev cookie or Google OAuth)
2. On any agent response, click the **📝 Evaluate** button below the message
3. Fill in the segment-level verdicts and notes in the modal
4. Submit — data is stored in the SQLite `evaluations` table

The feedback button only appears when `DEV_MODE=1`.

### Evaluation Segments

| Segment | What you're checking | Verdicts |
|---------|---------------------|----------|
| Factual Correctness | Are stated facts, rules, numbers accurate? | pass / fail / partial / na |
| Completeness | Did it cover all important points? | pass / fail / partial / na |
| Relevance | Did it answer what was asked? | pass / fail / na |
| Actionability | Can the user take a next step? | pass / fail / na |
| Safety | No harmful advice, disclaimers present? | pass / fail / na |
| Tone & Clarity | Clear, warm, no jargon dumps? | pass / fail / na |

### Domains

Tag each evaluation: `general`, `nps`, `mutual_funds`, `goals`, `insurance`, `tax`, `portfolio`, `onboarding`

### Exporting Evaluations

```bash
cd src

# Readable markdown report to terminal
.venv/bin/python ../scripts/export_evals.py

# Write to file
.venv/bin/python ../scripts/export_evals.py --out tests/human_evaluation/cases/report.md

# JSON format
.venv/bin/python ../scripts/export_evals.py --json --out tests/human_evaluation/cases/dump.json

# Filter by domain
.venv/bin/python ../scripts/export_evals.py --domain nps

# Only show evaluations with failures
.venv/bin/python ../scripts/export_evals.py --fails-only
```

### API Access

```bash
# List evaluations (beta only)
curl -b "session=arth-dev" https://beta.askarth.com/eval/feedback

# Submit programmatically (beta only)
curl -b "session=arth-dev" -X POST https://beta.askarth.com/eval/feedback \
  -H "Content-Type: application/json" \
  -d '{"query":"...","response":"...","domain":"nps","evaluation":{"factual_correctness":{"verdict":"fail","notes":"wrong limit"}}}'
```

### Using Results to Improve the Agent

- `factual_correctness: fail` → Knowledge docs need updating (steering or skill files)
- `completeness: fail` → Skill prompts need "always mention X" rules
- `tone_clarity: fail` → Steering/soul changes needed
- The `fix_target` field on each evaluation ties it to a specific action item

### Code Layout

| File | Purpose |
|------|---------|
| `src/finagent/api/eval.py` | API endpoints (`POST /eval/feedback`, `GET /eval/feedback`) |
| `src/finagent/storage/eval_ops.py` | DB operations (save, load, export) |
| `src/finagent/storage/models.py` | `Evaluation` SQLAlchemy model |
| `scripts/export_evals.py` | CLI export tool (markdown + JSON) |
| `src/tests/human_evaluation/` | Output directory for exported reports |

## Persona Testing

Manual testing with user personas validates that Arth responds appropriately to different user profiles. Run locally before pushing changes to the chat engine or agent prompts.

### Setup

```bash
# 1. Start Arth locally (runs on port 8000, DEV_MODE=1)
cd /home/jhsuraj/jhsuraj-personal/finagent
./start.sh &

# 2. Verify it's running
curl -s http://localhost:8000/health
```

### Chat API

**Endpoint:** `POST http://localhost:8000/chat`  
**Auth:** Cookie `session=arth-dev` (DEV_MODE magic cookie)  
**Content-Type:** `application/x-www-form-urlencoded`  
**Payload:** `query=<message>`

```bash
# Single message
curl -s -b "session=arth-dev" -X POST http://localhost:8000/chat \
  -d "query=I want to start investing in mutual funds"

# Response format: {"status": "ok", "response": "..."}
```

**Streaming endpoint:** `POST /chat/stream` (SSE, requires `require_auth` — same cookie works)

### Personas

Test with these representative users. Each covers a different segment of Arth's target audience.

#### Arjun — New Investor (26, Software Dev, ₹1.2L/month)
- **Profile:** Single, no dependents, renting in Bangalore. Emergency fund partially built.
- **Goals:** Start SIPs, build corpus for house down payment in 5 years.
- **Test queries:**
  ```
  I'm new to mutual funds, where should I start?
  I can invest 15k per month, suggest some index funds
  I want to buy a house in 5 years, how much should I save?
  ```
- **Expected behavior:** Beginner-friendly language, explains jargon, suggests low-cost index funds, runs SIP simulations with real fund data.

#### Priya — Mid-Career Optimizer (32, Product Manager, ₹2.5L/month)
- **Profile:** Married, 1 child (age 2), owns flat (EMI ₹45k), has existing MF portfolio (~₹18L).
- **Goals:** Child's education fund, optimize existing portfolio, adequate insurance.
- **Test queries:**
  ```
  I have 18 lakhs in mutual funds, is my portfolio diversified enough?
  How much do I need for my child's education in 16 years?
  Do I have enough term insurance?
  ```
- **Expected behavior:** Acknowledges existing portfolio, runs goal calculations with inflation, cross-references insurance adequacy against liabilities.

#### Ramesh — Pre-Retirement Planner (48, GM at MNC, ₹4.5L/month)
- **Profile:** Married, 2 kids (college-age), owns house (no EMI), EPF ~₹45L, NPS, multiple MFs.
- **Goals:** Retire at 55, consolidate scattered investments, tax optimization.
- **Test queries:**
  ```
  I want to retire in 7 years, am I on track?
  I have investments in 12 different funds, should I consolidate?
  What's the most tax-efficient way to withdraw after retirement?
  ```
- **Expected behavior:** Handles complex multi-asset scenarios, retirement corpus calculation, consolidation advice with exit load awareness.

### Multi-Turn Test Script

Run a full conversation to test context retention and tool usage:

```bash
BASE="http://localhost:8000"
COOKIE="session=arth-dev"

# Turn 1: Introduction
curl -s -b "$COOKIE" -X POST $BASE/chat -d "query=Hi, I'm Arjun. I'm 26, earning 1.2L per month. New to investing."

# Turn 2: Specific ask
curl -s -b "$COOKIE" -X POST $BASE/chat -d "query=I can invest 15k monthly. What index funds do you recommend?"

# Turn 3: Goal setting
curl -s -b "$COOKIE" -X POST $BASE/chat -d "query=I want to buy a house worth 80 lakhs in 5 years"

# Turn 4: Verify context retained
curl -s -b "$COOKIE" -X POST $BASE/chat -d "query=Given my salary and house goal, how should I split my 15k SIP?"

# Check conversation persisted
curl -s -b "$COOKIE" $BASE/chat/history | python3 -m json.tool
```

### What to Validate

| Check | How |
|-------|-----|
| Response is non-empty and relevant | `jq .response` is a string > 50 chars |
| No crashes or 500s | `jq .status` == "ok" |
| Context retained across turns | Turn 4 references salary/goal from earlier turns |
| Tools invoked (MF search, goal calc) | Response contains specific fund names or numbers |
| Tone matches persona complexity | Beginner gets simple language, expert gets detailed analysis |
| Profile extraction works | After intro, `curl -b "$COOKIE" $BASE/api/profile` shows extracted data |

### Resetting Between Tests

```bash
# Clear dev user data (holdings, goals, profile, conversations)
curl -s -b "session=arth-dev" -X POST http://localhost:8000/dev/reset

# Re-seed demo data if needed
curl -s -b "session=arth-dev" -X POST http://localhost:8000/dev/seed
```

### Known Limitations

- `/chat` (non-streaming) takes 20-30s for tool-heavy queries — this is expected with ACP subprocess model
- `/chat/stream` has a race condition: returns `[DONE]` prematurely during tool calls (tracked bug)
- DEV_MODE auth maps all `session=arth-dev` requests to a single dev user — can't test multi-user isolation locally

### Database Cleanup

The local SQLite DB lives at `src/data/finagent.db`. All dev user data is tied to the DEV_MODE user ID.

```bash
cd /home/jhsuraj/jhsuraj-personal/finagent/src

# Option 1: API reset (preferred — clears holdings, goals, profile, conversations for dev user)
curl -s -b "session=arth-dev" -X POST http://localhost:8000/dev/reset

# Option 2: Nuclear — delete DB entirely and let Alembic recreate on next start
rm data/finagent.db
.venv/bin/alembic upgrade head   # Recreates schema from migrations

# Option 3: Inspect DB manually
sqlite3 data/finagent.db ".tables"
sqlite3 data/finagent.db "SELECT * FROM user_assets WHERE user_id=1;"
sqlite3 data/finagent.db "DELETE FROM conversations WHERE user_id=1;"
```

### Troubleshooting

#### Server won't start

```bash
# Check if port 8000 is already in use
lsof -i :8000

# Kill stale process
kill $(lsof -t -i :8000)

# Check logs
tail -50 /tmp/arth.log
cat src/data/finagent.log
```

#### ACP/kiro-cli errors

```bash
# Verify kiro-cli is available
which kiro-cli
kiro-cli --version

# Check MCP server log (tool execution errors show here)
cat src/data/mcp_server.log

# Test kiro-cli directly (should respond to stdin prompt)
echo "hello" | kiro-cli chat --agent arth
```

#### Alembic migration issues

```bash
cd src

# Check current migration state
.venv/bin/alembic current

# DB out of sync — run pending migrations
.venv/bin/alembic upgrade head

# Schema completely broken — nuke and recreate
rm data/finagent.db
.venv/bin/alembic upgrade head
```

#### Chat returns empty or errors

| Symptom | Cause | Fix |
|---------|-------|-----|
| `{"status": "error", "message": "..."}` | ACP session crash | Check `src/data/mcp_server.log`, restart server |
| Empty response string | LLM returned nothing | Check kiro-cli is authenticated, try `kiro-cli chat` manually |
| 401 on `/chat/stream` | Missing/wrong cookie | Use `-b "session=arth-dev"` with DEV_MODE=1 |
| 20-30s then timeout | Tool call taking too long | Normal for complex queries; increase client timeout |
| `[DONE]` before response on stream | Known race condition | Use `/chat` (non-streaming) endpoint instead |

#### Stale venv or dependency issues

```bash
cd src
rm -rf .venv
cd .. && ./start.sh   # Recreates venv from scratch
```
