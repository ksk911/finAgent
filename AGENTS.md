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

Blog drafts live in the external marketing repo (`arth-marketing/content/seo/<slug>/draft.md`). To publish one here:

### 1. Add entry to `src/ui/data/blogs.json`

Each blog is a JSON object keyed by a short code (5 chars, e.g. `rd2dm`):

```json
{
  "rd2dm": {
    "slug": "switch-regular-to-direct-mutual-fund",
    "title": "How to Switch from Regular to Direct Mutual Fund (2026 Guide)",
    "meta_description": "One-line SEO description, ~155 chars max.",
    "image": "https://images.unsplash.com/photo-...",
    "read_time": "9 min read",
    "published": "2026-05-18",
    "status": "published",
    "faqs": [
      ["Question text?", "Answer text."],
      ["Another question?", "Another answer."]
    ],
    "body": "<p>HTML body content...</p>"
  }
}
```

**Fields:**
- `slug` — URL-friendly title (used in `/blogs/{code}/{slug}`)
- `meta_description` — explicit SEO description (falls back to first 160 chars of body if omitted)
- `image` — hero image (Unsplash URL or `/static/img/blog/{slug}/...`)
- `published` — date string `YYYY-MM-DD` (null for drafts)
- `status` — `"published"` or `"draft"` (only published articles appear on the site)
- `faqs` — optional array of `[question, answer]` pairs → generates JSON-LD FAQ schema for rich snippets
- `body` — full article as inline HTML (convert markdown → HTML, no newlines)

### 2. Convert markdown to HTML body

The `body` field is a single-line HTML string. Convert the draft markdown:
- Headings → `<h2>`, `<h3>`
- Paragraphs → `<p>`
- Lists → `<ul><li>`
- Tables → `<table><thead><tbody>`
- Images → `<img src="/static/img/blog/{slug}/filename.png" alt="...">`
- Separators → `<hr>`
- Bold/italic → `<strong>`, `<em>`

### 3. Copy chart images

```bash
cp /path/to/arth-marketing/content/seo/<slug>/charts/*.png \
   src/ui/static/img/blog/<slug>/
```

Image paths in the body should reference `/static/img/blog/<slug>/filename.png`.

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
