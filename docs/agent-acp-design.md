# Arth Agent Architecture — ACP + MCP

**Status:** Design draft
**Author:** Arth team
**Date:** 2026-05-15
**Predecessor:** `docs/agentic-actions-design.md` (regex-based action system, deprecated by this doc)

---

## TL;DR

Replace the regex-parsed `[ACTION: ...]` action system with native tool calling delivered through Kiro CLI's **Agent Client Protocol (ACP)** and an in-process **MCP server** that exposes Arth's domain operations.

| | Before (today) | After |
|---|---|---|
| Tool dispatch | LLM emits `[ACTION: name(...)]`; we regex-parse | LLM emits typed `tool_call`; ACP delivers it as JSON-RPC |
| Tool definitions | Python `SCHEMA` dicts merged into the system prompt | MCP server tool registrations; kiro-cli auto-injects |
| Argument coercion | Manual `int → float → str` fallback in `_parse_action_params` | JSON Schema validation by the model and MCP runtime |
| Agent loop | One LLM call → parse → execute → one followup LLM call | Real `while stop_reason != "end_turn"` loop driven by kiro-cli |
| Streaming | Tokens + custom `[ACTION_STATUS]` markers | Typed ACP events: `tool_call`, `tool_call_update`, `agent_message_chunk`, `end_turn` |
| Prompt size | Profile + snapshot + 10 messages + all tool descriptions every turn | Profile + snapshot + tool descriptions; chat history persisted in ACP session |
| Conversations per user | One implicit thread, history stored in our DB only | Many parallel conversations per user, each backed by its own ACP session |
| Session storage | N/A (regex was stateless) | Three places: kiro-cli RAM, `~/.kiro/sessions/cli/<uuid>.{json,jsonl}` on the host, our `conversations` table (the pointer); see §Session storage |
| Cost model | Per-token API billing (or CLI-free) | Kiro Pro plan credits (much cheaper than direct API at this volume) |

The verification probe (`scripts/acp_probe.py`) confirms ACP works: a tool-using turn produced typed `tool_call` and `tool_call_update` events, streamed `agent_message_chunk`s, and ended with `stopReason: "end_turn"`. Cost was ~0.05 credits.

---

## Goals and non-goals

### Goals

1. **Eliminate regex tool parsing.** Native function calling, typed arguments.
2. **Single agent, many tools.** No federation of specialist agents — the user's queries are inherently cross-domain.
3. **Real agentic loop.** Multi-step tool use without hand-coded choreography.
4. **Multi-conversation per user.** Each user has many parallel chat threads (e.g. "Term insurance research", "Should I prepay loan?", "Portfolio review"). Each thread has its own history and short-term context. All threads share the same base context: profile, goals, holdings, snapshot.
5. **Persistent sessions.** Stop replaying chat history into the prompt. ACP holds it.
6. **Authoritative chat history in our DB.** kiro-cli's session files are a cache, not the source of truth.
7. **Cost-bounded.** Use Kiro CLI Pro plan credits; no direct API calls in the hot path.
8. **Self-host friendly.** Works on Azure VM (beta) and prod with no managed-service dependencies. Single-host for now; multi-host postponed (see §Session storage).
9. **Backwards-compatible UI.** The browser SSE contract stays the same; only the FastAPI server changes how it gets events. UI gains a conversation list as a follow-up.

### Non-goals

- Re-implementing chat-history compaction (kiro-cli handles it).
- Fine-grained per-user agent configs (one Arth agent serves all users; tools take `user_id` as an argument).
- Multi-provider tool calling. Gemini / OpenAI providers stay on text-mode for now; only the kiro path gets ACP.
- Removing the existing `actions/*.py` files in one shot. We migrate tool by tool.
- **Multi-host deployment in this milestone.** ACP session files live on a single host's local filesystem. Going multi-host requires either sticky sessions or shared storage; both are out of scope here. See §Session storage for the future durability story (S3 sync).

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│                         BROWSER (UI)                                 │
│  Conversation list  ←─→  Chat input → SSE stream                     │
│                          renders text + action cards                 │
└────────────────────────────┬─────────────────────────────────────────┘
                             │ SSE: [ACTION_STATUS], [ACTION:component], text, [DONE]
                             ▼
┌──────────────────────────────────────────────────────────────────────┐
│                    FastAPI (finagent.api)                            │
│                                                                      │
│  /conversations    ─── list/create/archive conversations             │
│  /chat/stream      ─── send a turn on a specific conversation        │
│       │                                                              │
│       │  1. Auth → user_id                                           │
│       │  2. Look up conversation_id, validate ownership              │
│       │  3. Build wrapped prompt (profile + snapshot + user text)    │
│       │  4. Persist user message to messages table                   │
│       │  5. Stream ACP events → SSE → browser                        │
│       │  6. Persist assistant message + tool calls on end_turn       │
│       ▼                                                              │
│  ACPManager  (singleton per FastAPI worker)                          │
│   ├─ owns ONE long-running `kiro-cli acp --agent arth` subprocess    │
│   └─ multiplexes MANY ACP sessions (one per active conversation)     │
└────────────────────────────┬─────────────────────────────────────────┘
                             │ JSON-RPC 2.0 / stdio
                             ▼
┌──────────────────────────────────────────────────────────────────────┐
│              kiro-cli acp --agent arth                               │
│                                                                      │
│  - Runs the agentic loop (Claude inference happens here)             │
│  - Auto-mounts MCP servers from agent config                         │
│  - Maintains many sessions concurrently, addressed by sessionId      │
│  - Streams tool_call / tool_call_update / agent_message_chunk        │
│  - Persists each session to ~/.kiro/sessions/cli/<uuid>.{json,jsonl} │
└────────────────────────────┬─────────────────────────────────────────┘
                             │ MCP / stdio (spawned by kiro-cli)
                             ▼
┌──────────────────────────────────────────────────────────────────────┐
│              Arth MCP server (finagent.mcp_server)                   │
│                                                                      │
│  Exposes domain tools via FastMCP. Each tool accepts an optional     │
│  user_id parameter (auto-resolved from env if not provided):         │
│  - mf_analyze, mf_research                                           │
│  - goal_manage, goal_link                                            │
│  - profile_collect, profile_get                                      │
│  - insurance_search                                                  │
│  - compare_decisions  (cross-domain reasoner — new)                  │
│  - generate_snapshot                                                 │
│                                                                      │
│  Each tool calls into existing finagent code (storage, analytics,    │
│  connectors, models). NO duplication.                                │
└────────────────────────────┬─────────────────────────────────────────┘
                             │
                             ▼
┌──────────────────────────────────────────────────────────────────────┐
│                       STORAGE                                        │
│                                                                      │
│   finagent.db (SQLite) ── source of truth ──────────────────────┐   │
│   ├─ users, profiles, goals, holdings, snapshots                │   │
│   ├─ conversations  (id, user_id, acp_session_id, title, ...)   │   │
│   └─ messages       (conversation_id, role, content, meta)      │   │
│                                                                  │   │
│   ~/.kiro/sessions/cli/  ── kiro-cli's local cache ─────────────┤   │
│   ├─ <uuid>.json   (metadata + session state)                   │   │
│   ├─ <uuid>.jsonl  (append-only event log)                      │   │
│   └─ <uuid>.lock                                                │   │
│                                                                  │   │
│   conversations.acp_session_id  ──────────────────────► <uuid>──┘   │
│   (the only thing tying the two together)                            │
└──────────────────────────────────────────────────────────────────────┘
```

### Why these layers

- **FastAPI stays.** UI, auth, file upload, dashboards live here. It's the user-facing surface.
- **ACPManager is new.** Owns one long-running `kiro-cli acp` subprocess per FastAPI worker, multiplexes sessions over it via JSON-RPC. Replaces `KiroCLIProvider` for chat.
- **kiro-cli is the inference loop.** It owns the agent state, calls tools, manages context compaction. We don't reimplement any of that.
- **MCP server is new.** It's a thin façade over the existing `finagent.storage`, `finagent.analytics`, `finagent.connectors`. Tools are MCP tool registrations; their bodies are existing functions.
- **Domain code (`storage`, `analytics`, `connectors`, `models`) is unchanged.** This is the load-bearing observation — we are not rewriting domain logic.
- **Three-layer state model.** SQLite is truth. kiro-cli's session files are cache. The session ID in our DB is the only thing pointing across the boundary. Detailed in §Session storage.

---

## Package structure

The `finagent` package hosts both the FastAPI web app and the MCP server. They share the same domain code, the same SQLite database, and the same Python environment. Two entry points, one codebase.

```
src/
├── finagent/
│   ├── __init__.py
│   ├── __main__.py                 ← `python -m finagent` runs FastAPI (unchanged)
│   ├── main.py                     ← FastAPI app factory (unchanged)
│   ├── config.py
│   ├── auth.py
│   ├── freshness.py
│   │
│   ├── api/                        ← FastAPI routers (unchanged)
│   │   ├── chat.py                 ← MODIFIED: streams from ACPManager
│   │   ├── goals.py
│   │   ├── holdings.py
│   │   ├── profile.py
│   │   ├── overview.py
│   │   └── ...
│   │
│   ├── agent/                      ← NEW: ACP runtime + conversation management
│   │   ├── __init__.py
│   │   ├── acp_manager.py          ← Owns the long-running kiro-cli subprocess; multiplexes sessions
│   │   ├── conversation.py         ← Conversation lifecycle: get-or-create ACP session for a conversation_id
│   │   ├── event_translator.py     ← ACP events → SSE events (or yields ChatEvent)
│   │   └── prompt_builder.py       ← Builds the per-turn wrapped payload (profile + snapshot + user text)
│   │
│   ├── mcp_server/                 ← NEW: MCP tool surface for the agent
│   │   ├── __init__.py
│   │   ├── __main__.py             ← `python -m finagent.mcp_server` (kiro-cli launches this)
│   │   ├── server.py               ← FastMCP instance, registers tools
│   │   ├── context.py              ← Per-call context (resolves user_id from arg)
│   │   └── tools/                  ← One file per tool (MCP-native handlers)
│   │       ├── mf_analyze.py
│   │       ├── mf_research.py
│   │       ├── goal_manage.py
│   │       ├── profile_collect.py
│   │       ├── insurance_search.py
│   │       ├── compare_decisions.py
│   │       └── generate_snapshot.py
│   │
│   ├── actions/                    ← EXISTING: kept until migration complete
│   │   └── ...                     ← deleted file-by-file as MCP tools replace them
│   │
│   ├── llm/                        ← EXISTING: shrinks
│   │   ├── base.py
│   │   ├── registry.py
│   │   ├── kiro.py                 ← KEPT for non-chat LLM calls (extraction, classifier)
│   │   ├── gemini.py
│   │   └── gemini_api.py
│   │
│   ├── orchestrator/               ← EXISTING: shrinks dramatically
│   │   ├── engine.py               ← MODIFIED: thin wrapper that delegates to ACPManager
│   │   └── router.py               ← KEPT (still used for MF agent fast-path, optional)
│   │
│   ├── agents/                     ← EXISTING: only MF agent stays for now
│   │   ├── base.py
│   │   ├── mf.py                   ← Used by mf_analyze tool internally
│   │   └── onboarding.py           ← Profile extraction (LLM call, not agent)
│   │
│   ├── storage/                    ← MOSTLY UNCHANGED, two new modules
│   │   ├── conversation_ops.py     ← MODIFIED: refactored to support multi-conversation per user
│   │   ├── message_ops.py          ← NEW: messages keyed by conversation_id
│   │   └── ... (existing files unchanged)
│   ├── analytics/                  ← UNCHANGED
│   ├── connectors/                 ← UNCHANGED
│   ├── models/                     ← UNCHANGED
│   └── tracing/                    ← UNCHANGED
│
├── ui/                             ← UNCHANGED chat surface; gains a conversation list (separate task)
└── tests/
    ├── agent/                      ← NEW: ACP manager tests, session lifecycle, conversation routing
    └── mcp_server/                 ← NEW: tool tests (call directly, no agent)
```

### Key principles for the layout

1. **MCP server is its own subpackage** — `finagent.mcp_server`. Has its own `__main__` so `python -m finagent.mcp_server` is a runnable server.
2. **Tools are siblings of `actions/`, not a replacement folder.** During migration both exist. When all are migrated, `actions/` is deleted.
3. **Agent code (ACP runtime, conversation manager) is separate from `agents/`.** The legacy `agents/` folder is for old domain agents (MF, onboarding) that the MCP tools call into. Don't conflate "ACP runtime" with "domain expert."
4. **Shared dependency direction unchanged.** `api → agent → mcp_server → storage` and `agent → llm` (for non-chat use). MCP tools never import from `api`.

### Two run modes, one package

| Mode | Command | Used by | Description |
|---|---|---|---|
| Web app | `python -m finagent` | Users (via browser) | FastAPI on port 8000. Long-running. Owns the ACPManager (one per worker). |
| MCP server | `python -m finagent.mcp_server` | kiro-cli (auto-spawned) | stdio-based MCP server. Spawned per agent session. Short-lived. |

Both share the same package, same DB, same config. The MCP server reuses the FastAPI's database connection pattern but doesn't import FastAPI. The web app launches kiro-cli, which launches the MCP server — the chain is one-directional.

---

## Setup and runtime

### Local dev

```
$ cd src
$ pip install -e .                     # installs finagent package
$ ./start.sh                           # launches FastAPI + dev DB
```

Two new things on first run:

1. **Agent config installation.** A startup hook checks `~/.kiro/agents/arth.json` exists; if not, copies from `src/finagent/agent/agent_config.json` (template in repo).
2. **MCP server reachable.** The agent config points to `python -m finagent.mcp_server` with absolute path resolved at install time (or via `PYTHON_BIN` env var).

`scripts/install_arth_agent.py` (new) handles both — idempotent, safe to re-run.

### Production / beta

The systemd service runs `python -m finagent`. The agent config and MCP server live alongside the web app on the same VM. No new infrastructure. The `setup-beta.sh` and `update-beta.sh` scripts gain one step: run `install_arth_agent.py` after deps install.

### Per-conversation session lifecycle

Each user has many conversations. Each conversation is backed by exactly one ACP session over its lifetime.

```
User clicks "New conversation" (or first message ever)
   ↓
POST /conversations  → conversations row inserted (acp_session_id = NULL)
   ↓
First /chat/stream { conversation_id, text }
   ↓
ACPManager.ensure_started():
   - Idempotent. Spawns the single kiro-cli acp subprocess if not running.
   - Runs initialize handshake.
   ↓
ConversationRouter.get_or_create_session(conversation_id):
   - DB row has acp_session_id = NULL → call session/new on ACP
   - Persist returned sessionId to conversations.acp_session_id
   ↓
For each user message on this conversation:
   - Build wrapped prompt: <context>{profile}{snapshot}</context> + user_text
   - Persist clean user_text to messages table (NOT the wrapped form)
   - Send session/prompt with sessionId + wrapped prompt
   - Stream events back, translate to SSE, send to browser
   - On end_turn: persist assistant message + tool_call records to DB

User switches to a different conversation
   ↓
   - Different conversation_id → different acp_session_id
   - Same kiro-cli subprocess, just a different sessionId in JSON-RPC params
   - Agent sees that conversation's history only (cleanly isolated)
   - Profile + snapshot still injected — base context is shared

User returns next day
   ↓
   - Conversation list view → click one → POST /chat/stream
   - acp_session_id is in the DB
   - ACPManager calls session/load with that sessionId
   - If ACP returns 404 (cache lost, kiro-cli upgrade, etc.):
       - Fall back to session/new
       - Persist new sessionId
       - Optionally inject "earlier we discussed: ..." from DB messages
       - Surface a soft warning to the user

User archives or deletes a conversation
   ↓
   - Soft-delete the row (archived_at)
   - Optionally call ACP session/close
   - Filesystem files left in place; cleaned up by retention job (see §Session storage)
```

### Multi-tenant safety

- **One `kiro-cli acp` subprocess per FastAPI worker**, multiplexing many sessions. Sessions are independent on the wire, addressed by `sessionId` in every JSON-RPC message.
- All MCP tools require a `user_id` parameter (simple integer). The user_id is included in the prompt context (`<profile>` section includes `"user_id": N`) so the LLM passes it to every tool call. If the LLM fails to pass a valid user_id, the tool returns an auth error — **no fallback, no silent defaults**. This prevents cross-user data leakage from hallucinated tool calls.
- **No HMAC envelope required** — the MCP server is a local subprocess (not network-accessible), so the real auth boundary is Google OAuth at the FastAPI layer. The user_id parameter is a routing key, not a cryptographic proof.
- The MCP server is a single shared process spawned by kiro-cli. Per-call timeouts (5s) and async handlers prevent one tool from blocking others.
- Conversation ownership is enforced in FastAPI before any ACP interaction: `conversation.user_id == authenticated_user_id` is checked on every `/chat/stream` and `/conversations/*` request. ACP itself has no auth — it trusts whoever sends a valid `sessionId`. Ownership is our responsibility.

---

## Conversations: data model

A conversation is a thread of messages between a user and the agent. Each user has many. Each is backed by exactly one ACP session over its lifetime.

### Three layers of state

```
   STABLE (per user, shared across all conversations)
   ─ users, profiles, goals, holdings, snapshots
   ─ Lives in finagent.db
   ─ Injected into every conversation's prompt via prompt_builder
                           ↑
                           │
   CONVERSATIONAL (per conversation)
   ─ Chat history (turns)
   ─ Active flow state (e.g. mid-purchase)
   ─ Pronoun resolution context ("it" = which fund)
   ─ Lives in:
       (a) ACP session — kiro-cli's working memory + ~/.kiro/sessions/cli/<uuid>.jsonl
       (b) finagent.db `messages` table (our authoritative copy)
                           ↑
                           │
   IDENTITY (per request)
   ─ user_id (from auth)
   ─ conversation_id (from URL or message)
   ─ acp_session_id (lookup from conversation_id)
```

The base context (profile, snapshot, goals, holdings) is **the user's data, not the conversation's data**. Two parallel conversations about insurance and tax planning see the same profile. If the user adds a goal in conversation A, conversation B's next turn sees it because the prompt is rebuilt each turn from the latest DB state.

### Schema additions

```sql
-- New table
CREATE TABLE conversations (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    acp_session_id TEXT,                    -- kiro-cli's sessionId; NULL until first turn
    title TEXT,                             -- "Term insurance research"; nullable, auto-generated
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_message_at TIMESTAMP,
    archived_at TIMESTAMP                   -- soft delete
);
CREATE INDEX idx_conversations_user ON conversations(user_id, archived_at, last_message_at DESC);
```

The existing `messages` table (today keyed by `user_id`) gets a `conversation_id` foreign key. Migration creates one default conversation per user and reattaches all existing messages to it.

```sql
ALTER TABLE messages ADD COLUMN conversation_id INTEGER REFERENCES conversations(id);
CREATE INDEX idx_messages_conversation ON messages(conversation_id, created_at);
-- Migration (in code):
-- For each user with messages: insert a default conversation, set conversation_id on all messages.
```

### Prompt construction (the wrapped form)

Every `session/prompt` is wrapped:

```
<context>
<profile>{ "income": 285000, "expenses": 200000, "age": 30, "married": true, "kids": 1, ... }</profile>
<snapshot>You're saving ~30% of income. Term insurance gap is critical for a married parent. 80C utilised at ₹95K of ₹1.5L. MF portfolio XIRR 14% over 3 years.</snapshot>
</context>

User: I want to talk about insurance options.
```

What we save in `messages.content`: just `"I want to talk about insurance options."`. The wrapper is rebuilt fresh on every turn from the latest DB state. ACP's JSONL file will contain the wrapped form because that's what was sent on the wire — that's fine, we don't read from it.

The snapshot is the heavy lifter. If the snapshot is rich enough, the per-turn profile addition can be small (just the few stable fields). This is why the **living-snapshot** trigger (regenerate on data change, on session start, on N days) matters more in the multi-conversation world than in the single-thread one.

### UI implications

- New `/conversations` endpoint family: list, create, archive.
- Chat UI gains a left-side conversation list.
- New chat → new `conversations` row → fresh ACP session on first message.
- Switching conversations is purely a UI action; ACP doesn't care.

The very first migration ships with a default conversation per user so the existing single-thread UI keeps working. The conversation-list UI ships as a follow-up.

---

## Session storage

ACP session state lives in **three places**, each holding a different thing:

```
1. kiro-cli process memory                   (in-RAM, while subprocess is alive)
   Active session objects, pending tool calls, streaming buffers.
   Lifetime: until subprocess exits.

2. ~/.kiro/sessions/cli/<sessionId>.{json, jsonl, lock}    (host filesystem)
   .json   — session metadata + summary state (cwd, title, turns)
   .jsonl  — append-only event log (Prompt, AssistantMessage, ToolResults)
   .lock   — presence marker for active session
   Lifetime: forever, until manually deleted.

3. finagent.db                               (our SQLite, source of truth)
   conversations.acp_session_id               — pointer to (2)
   messages                                   — our authoritative chat history
   Lifetime: forever, transactional.
```

### Source of truth

**Our DB is authoritative for chat history.** Every user turn and every assistant turn is persisted to `messages` keyed by `conversation_id`. ACP's `.jsonl` is implementation detail — we never read from it for application logic.

Reasons:

- **Backup independence.** Backing up `finagent.db` is enough to preserve a user's data.
- **Query and search.** SQL on a structured table beats grepping JSONL.
- **Analytics, audit, debugging.** Joins to users, profiles, tools used.
- **Schema upgrade resilience.** If kiro-cli ships a new session format and old sessions don't load, we still have the conversation. Worst case we start a fresh ACP session and inject prior turns from our DB into the prompt.

### Session loss handling

Session loss is normal — assume it happens. Triggers include subprocess restart, kiro-cli upgrade with format change, manual cleanup, and (future) host migration.

When `session/load` returns an error:

1. Catch and log.
2. Call `session/new`, get a fresh `sessionId`.
3. Persist it to `conversations.acp_session_id`.
4. Optionally inject `<earlier_turns>...</earlier_turns>` summarising the last N messages from our DB into the next prompt.
5. Surface a soft, non-blocking notice to the user: "Started a fresh session for this conversation."

This path is wired from day one. Don't treat it as an exception case.

### Single-host dependency (current)

For the foreseeable future Arth runs on a single Azure VM. ACP sessions live in `~/.kiro/sessions/cli/` on that VM's local disk. Multi-host deployment is explicitly **out of scope** for this milestone.

What's required to operate this safely on one host:

- Add `~/.kiro/sessions/cli/` to backups alongside `data/finagent.db`. A nightly tarball is sufficient at our scale.
- Keep `cwd` stable across restarts. Always launch `kiro-cli acp` with the same working directory (the install dir of the FastAPI app, e.g. `/var/lib/arth`). Otherwise file-resolving tools or session-titling heuristics may behave inconsistently.
- Document `~/.kiro/sessions/cli/` as a state directory in runbooks; do not nuke it as part of a routine deploy.

### Future work: durable session storage via S3 sync (post-MVP)

Goal: make ACP session files durable and host-portable so we can survive host loss and eventually move to multi-host without sticky sessions.

Sketch:

```
                    ┌──────────────────────────────────┐
                    │ Host's local FS  (working set)   │
                    │ ~/.kiro/sessions/cli/            │
                    │  ├ <uuid>.json                    │
                    │  └ <uuid>.jsonl                   │
                    └──────────────┬───────────────────┘
                                   │ background sync
                                   ▼
                    ┌──────────────────────────────────┐
                    │ S3 bucket  arth-acp-sessions/    │
                    │  ├ <uuid>.json                    │
                    │  └ <uuid>.jsonl                   │
                    │ Versioned, encrypted, lifecycle. │
                    └──────────────────────────────────┘
                                   │
                                   ▼
              On `session/load` miss → restore from S3 → retry
```

Components:

- **`finagent.agent.session_sync`** — background asyncio task in the FastAPI process. Watches `~/.kiro/sessions/cli/` for changes (inotify on Linux, polling fallback). On change, uploads `.json` + `.jsonl` to S3 with `<sessionId>.{json,jsonl}` keys.
- **Restore-on-miss** — when `session/load` returns 404, before falling back to `session/new`, attempt to download `<sessionId>.{json,jsonl}` from S3 to local FS, then retry `session/load`.
- **Eventual consistency** — sync is best-effort, eventual. A user message immediately followed by a host crash may lose the last few turns *in ACP* but our DB still has them, so worst case we hit the session-loss handler above.
- **Retention** — apply S3 lifecycle policy: keep active conversations indefinitely, expire archived/deleted conversations after 90 days.
- **Encryption** — server-side encryption with KMS key. Session JSONLs contain user financial discussion; treat as sensitive.
- **Idempotency** — sync writes are last-write-wins on object key; safe across restarts.

Why S3 (or any object store) and not the DB:

- Files are append-only and can grow large (tens of MB for long conversations); not a fit for SQLite rows.
- Cheap, durable, no operational burden.
- Pluggable: behind a `SessionBackupStore` interface; swap S3 for Azure Blob, GCS, or local cross-host NFS.

What multi-host gets us *after* S3 sync exists:

- Sticky sessions go away. Any worker can restore and serve any conversation.
- Host loss recovery is automatic.
- Disaster-recovery story is one S3 bucket plus a DB backup.

This is **explicitly post-MVP**. The single-host design ships first, validated end-to-end. The S3 sync is additive — no schema or protocol changes required to add it later.

---

## Tool design conventions

Codifying what we already agreed in earlier brainstorms:

### Naming

- **Namespace by domain.** `mf_*`, `goal_*`, `insurance_*`, `loan_*`, `tax_*`, `profile_*`.
- **Verb form action.** `mf_analyze`, not `analyze_mf`. Reads better in selection context.

### Granularity

- **Consolidate read tools.** `mf_analyze(aspects=["performance", "risk", "stress", "sip_sim"])` instead of four siblings.
- **Consolidate CRUD.** `goal_manage(action="create"|"update"|"link"|"delete", ...)` instead of four siblings.
- **Keep cross-domain reasoning explicit.** `compare_decisions(options=[...])` is a deliberate first-class tool, not folded into anything.

### Description quality (Anthropic best practices)

Every tool gets a 3–4 sentence description covering: what it does, when to use it, **when not to use it**, parameter semantics, key caveats. Existing one-liner schemas (`"Get historical performance"`) are insufficient.

### Response shape

```python
{
    "agent_summary": "Axis Bluechip 5Y CAGR is 14.2%, above category median.",  # for the LLM
    "ui_data": { ... rich payload for the browser ... },                          # for the UI
    "ui_component": "fund_performance_card",                                       # which renderer
}
```

The MCP tool returns this structured shape. The ACPManager extracts `agent_summary` for the model's context (kiro-cli passes it to Claude as the tool's `tool_result`), and the `ui_data + ui_component` for the SSE stream. **`ui_data` is never re-fed to the model** — that was the old bug where 30-fund tables ate context.

### Reads vs writes

- **Reads** that the snapshot already covers → don't expose as tools (e.g. "what's my income"). The snapshot in the per-turn prompt handles it.
- **Reads with parameters** that can't be pre-baked → tools (e.g. `mf_analyze(scheme=X, aspects=[...])`).
- **Writes** → always tools (`goal_manage`, `profile_collect`).
- **External lookups** → always tools (`insurance_search`, `mf_research`).

---

## Migration plan

### Phase 0: Spike (this week, 2 days)

- [x] Verify ACP wire format with `scripts/acp_probe.py`. **Done.**
- [ ] Build minimal MCP server with one tool (`goal_create`).
- [ ] Update `arth-probe` agent config to mount the MCP server.
- [ ] Run a tool-using turn end-to-end: probe → kiro-cli → MCP → goal saved → events streamed.

**Exit criteria:** A goal is created in the DB via an ACP turn calling our MCP tool. Wire transcript captured.

### Phase 1: Foundation (week 1)

- [ ] **DB migration:** add `conversations` table; add `conversation_id` FK to `messages`; backfill a default conversation per existing user and reattach their messages.
- [ ] `finagent.storage.conversation_ops` and `message_ops` modules.
- [ ] `finagent.agent` subpackage: `ACPManager` (single subprocess, multiplexes sessions), `ConversationRouter` (conversation_id → ACP session), `EventTranslator`, `prompt_builder` (assembles the wrapped `<context>...</context>` payload).
- [ ] `finagent.mcp_server` subpackage scaffolding with FastMCP. HMAC envelope for `user_id` validation.
- [ ] Migrate two tools: `goal_manage` (consolidates 3 existing) and `profile_collect` (existing).
- [ ] New `/conversations` API: list, create, archive.
- [ ] New `/chat/stream` path that uses ACPManager when `ACP_MODE=1`. Old regex path stays as fallback.
- [ ] Session-loss handler: on `session/load` 404, transparently `session/new` and continue.
- [ ] Agent config installer script (`scripts/install_arth_agent.py`) + integration into `setup-beta.sh`.

**Exit criteria:** With `ACP_MODE=1`, the chat flow runs through ACP+MCP for the two migrated tools. Without it, old regex path runs. Side-by-side parity tested.

### Phase 2: Tool migration (weeks 2–3)

- [ ] Migrate remaining tools one by one:
  - `mf_analyze` (consolidates 4 existing fund_* tools)
  - `mf_research` (new — pulls research mode out of MFAgent into a tool)
  - `insurance_search` (rename of search_term_insurance, scoped for future expansion)
  - `generate_snapshot` (existing)
- [ ] Build `compare_decisions` tool (new — the cross-domain reasoner).
- [ ] Living-snapshot trigger: `generate_snapshot` runs on data-change events, not just first turn.

**Exit criteria:** All 12 existing actions are either replaced by an MCP tool or deleted as redundant. Regex path still available behind a flag for fallback.

### Phase 3: Cleanup (week 4)

- [ ] Delete `actions/` package.
- [ ] Delete `_advisor_respond_stream` regex parsing.
- [ ] Remove the dual-path feature flag.
- [ ] Update `ARCHITECTURE.md` to reflect the new model.
- [ ] Documentation: how to add a new MCP tool.

**Exit criteria:** Single code path, no regex action parsing anywhere, all tests green on beta.

---

## Configuration

### Agent config (`~/.kiro/agents/arth.json`)

```json
{
  "name": "arth",
  "description": "Arth — Indian financial advisor",
  "prompt": "<see prompt_builder.py>",
  "model": "claude-sonnet-4.6",
  "mcpServers": {
    "arth-tools": {
      "command": "/path/to/python",
      "args": ["-m", "finagent.mcp_server"],
      "env": {
        "ARTH_DB_PATH": "/path/to/finagent.db",
        "ARTH_MCP_SECRET": "<rotated per deploy>"
      }
    }
  },
  "tools": ["@arth-tools"],
  "allowedTools": ["@arth-tools"],
  "useLegacyMcpJson": false
}
```

- **No built-in tools** (`fs_read`, `execute_bash`) for the production agent. We don't want the agent doing file I/O or shell.
- **`@arth-tools`** wildcards in all tools from our MCP server.
- **Model is pinned** to `claude-sonnet-4.6`. Cheap-fast-good. Can switch to `auto` if quality issues appear.

### Environment

- `ARTH_DB_PATH` — points the MCP server at the same SQLite file the FastAPI app uses.
- `ARTH_MCP_SECRET` — 32-byte secret shared between FastAPI and MCP server. Retained for legacy envelope verification (backward compat) but no longer required for tool calls. Kept in env, not in DB.
- `ARTH_ACP_MODE` — `1` to route chat through ACP+MCP; `0` (or unset) keeps the legacy regex path. Used during Phase 1–2 for parity testing.
- `ARTH_SESSION_BACKUP_S3_BUCKET` (optional, post-MVP) — when set, enables background sync of `~/.kiro/sessions/cli/` to S3. Unset = local-only.
- `KIRO_LOG_LEVEL` — bumped to `debug` on beta for first 2 weeks of rollout.

---

## Failure modes and recovery

| Failure | Detection | Recovery |
|---|---|---|
| kiro-cli subprocess crashes mid-turn | EOF on stdout / non-zero exit | Mark all in-flight sessions as needing reload; respawn subprocess; reissue the user's last prompt or surface error |
| MCP server crashes | kiro-cli logs error in `tool_call_update` | Tool returns error to model; model can apologise or retry |
| Tool raises exception | MCP server catches, returns error JSON | Same as above |
| ACP session lost (`session/load` returns 404) | Restore from S3 if enabled, else fall back to `session/new`; optionally inject prior turns from our DB; surface soft notice to user |
| Schema upgrade in kiro-cli session format | Detected on `session/load` parse error | Same as session lost |
| Free-tier credit exhaustion | kiro-cli returns auth/quota error | Pause chat for the conversation, surface user-friendly error; the regex path (Phase 1–2) can serve as emergency fallback |
| Tool selection wrong | LLM calls wrong tool | Investigate description quality; iterate |
| `~/.kiro/sessions/cli/` filled disk | Disk-full error on session writes | Retention job; alert; if S3 sync enabled, can prune local files aggressively |

The key safety property: **no user data is ever lost on agent failure.** All writes happen via MCP tools, which call SQLite directly. If the agent crashes mid-turn, the DB is consistent. If a tool crashes mid-write, SQLite transactions roll back. Chat history is in our DB, not (only) in kiro-cli's session files.

---

## Cost model

From the probe:

- One tool-using turn (shell calc): ~0.05 credits
- One non-tool turn: ~0.02 credits (estimated)
- Realistic Arth turn (profile lookup + 1–2 tool calls + reply): ~0.10–0.20 credits

Kiro Pro plan = ~1000 credits/month. Conservative budget: **5,000 turns/month per user** at our complexity. For 50 active users at 100 turns/month each = 5,000 total turns = within plan. Beyond that, scale Pro plan up or move to direct API.

Compare to the alternative: Claude Sonnet API direct at ~$0.27/turn = $1,350/month for the same volume. Kiro Pro is ~$50/month equivalent. **27x cheaper.**

---

## Open questions (now decided)

The previous draft of this doc had these as open questions. They are now committed; recorded here with rationale.

1. **Single MCP server or per-user MCP server? → Single shared process.**
   One MCP process spawned by kiro-cli, serving all users in the FastAPI instance. Every tool requires a `user_id` parameter (simple integer from the profile context). If the LLM doesn't pass it, the tool returns an auth error — no fallback. The MCP server is a local subprocess, not network-accessible; the real auth boundary is Google OAuth at the FastAPI layer.
   *Risk:* a hung tool blocks others. Mitigation: per-call 5-second timeout, async handlers, no blocking I/O in tool bodies.

2. **How to inject per-user context (profile, snapshot)? → Inject on every turn.**
   Wrap each `session/prompt` payload as `<context>{profile_json}{snapshot}</context>\n\nUser: {text}`. Our DB stores only the clean user text in `messages`; the wrapper is rebuilt fresh each turn from the latest profile + snapshot. ACP's `.jsonl` will contain the wrapped form because that's what was on the wire — we don't read it for application logic. Living-snapshot keeps the per-turn payload from bloating.

3. **Where does the long-running ACPManager live in FastAPI? → One per worker, multiplexes sessions.**
   Single `kiro-cli acp` subprocess per FastAPI worker process. Hosts every active conversation as a separate ACP session, addressed by `sessionId` in JSON-RPC params. Process-local in-memory map of `sessionId → SessionState`. If we go multi-worker, each worker spawns its own subprocess; sessions are not shared across workers (which is fine — load-balance by sticky `conversation_id` if needed).

4. **Conversations per user → Many.**
   See §Conversations. New `conversations` table; each row maps to one ACP session. Phase 1 ships with a default conversation per user so existing single-thread UI keeps working; conversation-list UI follows.

5. **ACP session storage → kiro-cli local files now, S3 sync later.**
   See §Session storage. Single host, local filesystem for now. Backup `~/.kiro/sessions/cli/` alongside the DB. Post-MVP: background sync to S3 for durability and multi-host portability.

6. **Do we keep the intent classifier? → Drop it.**
   The single agent with high-quality tool descriptions will route correctly. The classifier was a workaround for poor regex tool selection. If accuracy issues appear post-migration, revisit with `tool_choice: "any"` style hints rather than re-adding a separate classifier call.

7. **What happens on Kiro auth issues / quota exhaustion / network outage?**
   Surface a user-friendly error and pause the chat for that conversation. No silent failover to a different LLM mid-turn — that's worse than a clean failure. While the regex path still exists (Phase 1–2), it can serve as an emergency fallback behind the same feature flag.

8. **Tracing / observability?**
   ACP gives us `meteringUsage` and `contextUsagePercentage` per turn for free. Log them per conversation. Phoenix/OTel tracing for tool calls is desirable but post-Phase 3.

---

## Decision log

| Decision | Choice | Rationale |
|---|---|---|
| One agent or many | **One** | Cross-domain queries are the product; specialists are blind to each other |
| Native tool calling vs regex | **Native via ACP** | Anthropic's recommended pattern; verified working |
| Where tools live | **MCP server in same package** | Reuses storage/analytics directly; no duplicated logic |
| MCP server lifecycle | **Single shared process per FastAPI instance** | Simpler than per-user; user_id from context or env |
| Conversations per user | **Many** (each with its own ACP session) | Users want parallel topics; base context is shared |
| Authoritative chat history | **Our SQLite (`messages` table)** | Backup, query, audit, kiro-cli format-upgrade resilience |
| ACP subprocess model | **One per FastAPI worker, multiplexes sessions** | Lean; sessions independent on the wire by `sessionId` |
| Session storage durability (now) | **Local FS, single-host, included in backups** | Single Azure VM today; sufficient at this scale |
| Session storage durability (later) | **Background S3 sync, restore-on-miss** | Post-MVP; unlocks multi-host without sticky sessions |
| Per-turn context injection | **Wrap into every `session/prompt`** | Stateless, robust, snapshot keeps it small |
| Intent classifier | **Dropped** | Replaced by good tool descriptions; saves an LLM call per turn |
| Agent config location | **`~/.kiro/agents/arth.json`, installed by script** | Standard kiro-cli convention; idempotent install |
| LLM provider for chat | **kiro-cli (Pro plan)** | 27x cheaper than direct API at our volume |
| LLM provider for non-chat (extraction, etc.) | **Existing — kiro CLI text mode or Gemini Flash** | Cheap, doesn't need tool calling |
| ACP transport | **stdio (default)** | Works everywhere; HTTP transport is draft |
| Migration approach | **Side-by-side with `ACP_MODE` flag, then cut over** | De-risks rollout; allows parity testing |

---

## Appendix A — Probe transcript reference

See `scripts/acp_probe.py` and `~/acp_probe_received.json`. Summary of events for one tool-using turn:

```
client → initialize
agent  ← {protocolVersion: 1, agentCapabilities: {...}}
client → session/new
agent  ← {sessionId: "...", modes: {...}}
client → session/prompt {prompt: [{type: "text", text: "..."}]}
agent  ← session/update {sessionUpdate: "tool_call_chunk", toolCallId, title, kind}
agent  ← session/update {sessionUpdate: "tool_call", toolCallId, rawInput, kind, title}
agent  ← session/update {sessionUpdate: "tool_call_update", toolCallId, status: "completed", rawOutput}
agent  ← session/update {sessionUpdate: "agent_message_chunk", content: {type: "text", text: "..."}}
   ... more agent_message_chunk ...
agent  ← _kiro.dev/metadata {meteringUsage: [...], turnDurationMs: 4310}
agent  ← {result: {stopReason: "end_turn"}, id: 2}
```

This is the contract `EventTranslator` will speak.

---

## Appendix B — What we are NOT doing

- Not rebuilding the LLM provider abstraction. `LLMProvider` ABC stays for non-chat uses.
- Not rebuilding the FastAPI router structure. Routes stay where they are.
- **Not** rewriting domain code in `storage`, `analytics`, `connectors`, `models`. MCP tools call into the existing functions unchanged.
- Not changing the UI's SSE event vocabulary. Preserved by `EventTranslator`. (The UI does grow a conversation list as a follow-up task; not part of this milestone's chat path.)
- Not changing how onboarding cards work. Profile cards are still POST endpoints; only chat flow goes through ACP.
- Not adopting agent frameworks (LangChain, CrewAI). kiro-cli is the framework.
- Not implementing multi-host deployment. Single Azure VM is the deployment target. S3 sync is post-MVP, not part of this milestone.
- Not implementing the conversation-list UI in this milestone. Phase 1 ships with one default conversation per user; the list UI is a follow-up that builds on the same APIs.

What we **are** changing in storage:

- New `conversations` table.
- `messages` gets a `conversation_id` foreign key.
- Migration backfills a default conversation per existing user.
- New `conversation_ops.py` and `message_ops.py` modules.
