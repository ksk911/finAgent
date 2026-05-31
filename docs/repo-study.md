# finAgent — Architecture Overview

**Stack:** FastAPI backend + kiro-cli (Claude-powered agent) + SQLite/Postgres + MCP server

## Repository Structure

```
finAgent/
├── agent/                    # Agent definitions (source of truth for Arth)
│   ├── arth/                 # Production agent
│   ├── arth-test/            # Beta/test agent (same tools, separate DB)
│   └── README.md             # Agent architecture docs
├── src/finagent/             # Backend application
│   ├── api/                  # FastAPI routes (chat, auth, goals, holdings, etc.)
│   ├── kiro/                 # Kiro-cli ACP integration layer
│   ├── mcp_server/           # MCP tools server (6 tools)
│   ├── analytics/            # NAV history, returns, goal calculator
│   ├── storage/              # SQLAlchemy models + CRUD ops
│   ├── models/               # Domain models (Goal, MF, Profile)
│   ├── connectors/           # External data connectors (AMFI, CAMS)
│   └── orchestrator/         # Thin shim (legacy -- everything now flows via ACP)
├── scripts/                  # install_arth_agent.py, reddit, etc.
└── src/tests/                # Extensive test suite
```

## Agent System (the core)

**Agent identity** is defined in `agent/{arth,arth-test}/` with a 3-layer context model:

| Layer | Location | Load Model | Purpose |
|-------|----------|------------|---------|
| soul.md | Inlined into agent.json prompt | Always in context | Identity, formatting, hard guardrails |
| steering/*.md | Referenced via file:// resources | Always in context | Persistent conventions (currency, tool discipline) |
| skills/*/SKILL.md | Referenced via skill:// resources | Loaded on description match | Per-intent workflows (analyze, recommend, research) |

### 3 Skills

- **analyze-mutual-fund** — Takes a fund name, resolves via mf_search → mf_analyze, returns performance/risk
- **recommend-mutual-funds** — Category-based search with direct_only=True, sorted by expense ratio
- **research-guide** — Defines trusted sources, citation rules, Direct > Regular, Growth > IDCW principles

### Agent config (agent.json)

- Model: null (kiro-cli defaults to Claude Sonnet/Opus)
- Tools: @arth-tools (MCP), web_search, web_fetch, read
- read scoped to agent/<name>/** (so skills can self-load)
- web_fetch trusted domains whitelist: 17 Indian finance domains

## Runtime Flow (ACP path)

```
User message
  → FastAPI /chat/stream
    → PromptBuilder.build(user_id, text)
      → "<context><profile>{user_id, name}</profile></context>\n\nUser: {text}"
    → ConversationRouter.get_or_create_session(conversation_id, user_id)
        → ACPManager.ensure_started()
          → spawns `kiro-cli acp --agent arth --trust-all-tools`
        → session/new or session/load
        → On session-loss: build <earlier_turns> from DB
    → ACPManager.prompt(session_id, wrapped_prompt) → JSON-RPC over stdio
        → kiro-cli runs the agent (Claude) with MCP tools + steering + skills
    → EventTranslator → SSE stream to browser
```

## MCP Tools (6 tools at arth-tools server)

| Tool | Purpose |
|------|---------|
| mf_search | Fuzzy search AMFI database → returns amfi_code + metadata |
| mf_analyze | By AMFI code: CAGR, volatility, Sharpe, drawdown, stress tests, SIP sim |
| portfolio_view | User's own holdings across MF, FD, gold, real estate, loans, etc. |
| goal_manage | CRUD for financial goals (create/update/link/delete) |
| profile_collect | Persist structured profile data extracted by the agent |
| insurance_search | Term insurance plan comparison (static data) |

All tools require user_id for auth. Tool bodies are deterministic — no LLM calls inside tools (R16 compliance).

## Key Design Decisions

1. **Thin prompt, tools-first** — Identity context is just user_id + name. All domain data (holdings, goals) is fetched on-demand by the agent via MCP tools — not pre-loaded into every prompt.

2. **Dual agent (arth vs arth-test)** — Separate agent configs allow testing steering/skill changes on beta before mirroring to prod. The installer (scripts/install_arth_agent.py) materializes templates with sentinel substitution.

3. **ACP multiplexing** — One long-running kiro-cli subprocess per FastAPI worker, many ACP sessions multiplexed over JSON-RPC. Session-loss recovery injects <earlier_turns> from DB.

4. **SSE contract** — Agent responses stream to browser with legacy vocabulary: [ACTION_STATUS], [ACTION:component] {json}, plain text, [DONE]. ui_component/ui_data from tool results drive the frontend but are stripped from model context.

5. **No hardcoded financial data** — soul.md explicitly bans naming NAVs/returns from memory. Steering enforces "use tools, don't guess." Tax data lives in web_search against trusted domains, not in agent context.