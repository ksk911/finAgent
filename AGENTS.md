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

```bash
cd src

pytest                    # Unit tests only (~5s)
pytest -v                 # Verbose output
pytest -m e2e             # E2E tests (needs LLM CLI)
pytest -m ""              # Everything (unit + E2E)
pytest tests/models/      # Specific directory
```

- Unit tests don't need an LLM — they mock or skip LLM calls.
- E2E tests call a real LLM (kiro-cli or gemini) and take ~60-90s.
- Always run `pytest` before pushing to `dev`.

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

# 2. Make changes, run unit tests
cd src && python -m pytest tests/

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

Blog drafts live in the external marketing repo (`arth-marketing/content/seo/<topic>/draft.md`). Use the `publish_blog.py` script for deterministic work, and handle creative metadata yourself.

### Workflow

#### Step 1: Read the markdown draft and decide metadata

Read the draft file. Based on the content, decide:
- **slug** — short, keyword-rich, URL-friendly (e.g. `tax-saving-1-5-2cr-salaried-india`)
- **code** — 5-char alphanumeric identifier (e.g. `txs15`)
- **meta_description** — SEO description, ~155 chars, includes primary keyword
- **faqs** — 3–5 question/answer pairs suitable for JSON-LD rich snippets
- **date** — publish date (usually today, `YYYY-MM-DD`)

#### Step 2: Run the script with your metadata

```bash
src/.venv/bin/python3 scripts/publish_blog.py /path/to/draft.md \
    --slug "tax-saving-1-5-2cr-salaried-india" \
    --code "txs15" \
    --meta-description "Earning ₹1.5–2 Cr salary? Your effective rate is ~39%. Here are the verified legal options." \
    --faqs-json '[["Q1?","A1"],["Q2?","A2"]]' \
    --date "2026-05-28"
```

The script handles:
- ✅ Markdown → single-line HTML conversion (body field)
- ✅ Image path rewriting (`charts/*.png` → `/static/img/blog/{slug}/...`)
- ✅ Copying chart images to `src/ui/static/img/blog/{slug}/`
- ✅ Read time calculation
- ✅ Title extraction from H1
- ✅ Writing the entry to `blogs.json` (inserted at top = newest)

Use `--dry-run` to preview without writing.

#### Step 3: Verify

After publishing, check:
- Blog index: `http://localhost:8000/blogs` (new article should be featured)
- Article page: `http://localhost:8000/blogs/{code}/{slug}`
- View source: confirm `<link rel="canonical">`, `<meta name="description">`, and FAQ JSON-LD

### blogs.json Schema Reference

```json
{
  "code5": {
    "slug": "url-friendly-title",
    "title": "Full Article Title",
    "meta_description": "SEO description, ~155 chars.",
    "image": "/static/img/blog/{slug}/hero.png",
    "read_time": "9 min read",
    "published": "2026-05-28",
    "status": "published",
    "faqs": [["Question?", "Answer."]],
    "body": "<p>Single-line HTML...</p>"
  }
}
```

### SEO Checklist

- [x] `meta_description` set (155 chars, includes primary keyword)
- [x] `faqs` array populated (if article has FAQ section)
- [x] Canonical URL auto-generated → `https://askarth.com/blogs/{code}/{slug}`
- [x] H1 rendered from `title` field in template
- [x] OG/Twitter meta tags auto-populated

### Ordering

The `/api/blogs` endpoint returns published articles sorted by `published` date descending. The newest article is featured (large card) on the blog index page.
