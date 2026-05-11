# Contributing to Arth

Thanks for your interest in contributing! This guide covers local setup, testing, and the PR workflow.

## Local Development Setup

```bash
git clone https://github.com/Suraj1074/finagent.git
cd finagent/src

# Create and activate virtual environment
python3.11 -m venv .venv
source .venv/bin/activate

# Install with dev dependencies
pip install -e ".[dev]"

# Copy default config
cp config.toml.example config.toml
# Edit config.toml — add your Gemini API key or set default = "auto" for CLI

# Run the app
python -m finagent.main
```

Open **http://localhost:8000** to verify.

## Running Tests

```bash
cd src

# Run all unit tests
pytest

# Run a specific test file
pytest tests/models/test_goal_calculator.py

# Run with verbose output
pytest -v

# Include E2E tests (requires kiro-cli or gemini CLI installed)
pytest -m e2e

# Run everything (unit + E2E)
pytest -m ""
```

- Unit tests run fast (~5s) and don't need an LLM.
- E2E tests call a real LLM and take ~60-90s. They're skipped by default.

## Environments

| Environment | URL | Branch | Auth |
|-------------|-----|--------|------|
| **Prod** | https://captwist.in | `main` | Google OAuth |
| **Beta** | https://beta.captwist.in | `dev` | Magic cookie or Google OAuth |

## Workflow

1. **Fork** the repo and clone your fork
2. **Branch** from `dev`: `git checkout -b feature/my-feature dev`
3. **Code** — follow the conventions in [AGENTS.md](./AGENTS.md)
4. **Test** — run `cd src && pytest` and make sure everything passes
5. **Commit** — use conventional commits: `feat:`, `fix:`, `refactor:`, `docs:`
6. **Push** and open a PR against `dev`

### Testing on Beta

Push to `dev` triggers auto-deploy to beta.captwist.in (~60s). Verify with:

```bash
# Seed test data
curl -b "session=finbestie-dev" -X POST https://beta.captwist.in/dev/seed

# Check it works
curl -b "session=finbestie-dev" https://beta.captwist.in/holdings
curl -b "session=finbestie-dev" https://beta.captwist.in/overview

# Reset when done
curl -b "session=finbestie-dev" -X POST https://beta.captwist.in/dev/reset
```

### Branch Rules

- `main` — requires PRs + GPG-signed commits
- `dev` — direct push OK, auto-deploys to beta

## Configuration

The config file lives at `src/config.toml`:

```toml
[llm]
default = "auto"        # auto-detects: kiro-cli → gemini-api → gemini CLI

[llm.api]
# gemini_key = ""       # or set GEMINI_API_KEY env var

[server]
host = "0.0.0.0"
port = 8000
```

| Setting | What it does |
|---------|-------------|
| `llm.default = "auto"` | Auto-detects installed LLM CLI (kiro-cli, claude, gemini) or API key |
| `llm.default = "gemini-api"` | Uses Gemini API key from env or config |
| `server.port` | Change the port (default 8000) |

## Coding Conventions

- Python 3.11+, type hints everywhere
- `dataclasses` for models, `ABC` for interfaces
- `async/await` throughout — FastAPI is async
- Dependency flow: `api → orchestrator → agents → {models, llm}` ← `connectors → models`
- No circular imports — models and llm are leaf modules

## Architecture Decisions (Do Not Revisit)

These are settled. Don't propose alternatives:

- Deterministic routing (no LLM tool-picking)
- Rich domain models per product type
- No agent frameworks (no LangChain/CrewAI)
- SQLite local-first storage
- Action markers in LLM output (`[ACTION: ...]`)

See [ARCHITECTURE.md](./ARCHITECTURE.md) for full rationale.

## License

MIT — see [LICENSE](./LICENSE).
