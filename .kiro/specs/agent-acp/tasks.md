# Implementation Plan: agent-acp

## Overview

Convert the Arth `agent-acp` design into a series of prompts for a code-generation LLM that will implement each step with incremental progress. Each prompt builds on the previous ones, and ends with wiring things together. There is no hanging or orphaned code that isn't integrated into a previous step. Focus is exclusively on tasks that involve writing, modifying, or testing code.

The plan is organised into six milestones, each independently shippable:

- **Milestone A — Storage refactor and conversations schema.** Adds `conversations` and `messages.conversation_id` via Alembic, exposes them via the storage layer, and migrates the existing chat history. The legacy regex chat path keeps running on top of the new storage.
- **Milestone B — MCP server and agent-config installer.** Stands up `finagent.mcp_server`, the four production MCP tools (`goal_manage`, `profile_collect`, `mf_analyze`, `insurance_search`), the HMAC envelope, and the `~/.kiro/agents/arth.json` and `arth-test.json` installers. Standalone runnable; tools callable via probe scripts and `kiro-cli`.
- **Milestone C — ACP runtime.** Builds `ACPManager`, `ConversationRouter`, `EventTranslator`, `PromptBuilder`, and the session-loss handler; wires them up behind a dev-only switch (`ARTH_ACP_MODE=1`) for end-to-end testing alongside the legacy path.
- **Milestone D — Cutover.** Replaces the regex chat handler with the ACP path, removes the `ARTH_ACP_MODE` switch, and deletes `src/finagent/actions/`, `extract_profile_data`, `classify_intent`, `MFAgent.analyze`/`deep_dive` LLM calls, and `generate_snapshot` from active dispatch. Verifies R11's "no production LLM calls outside ACP" property.
- **Milestone E — Observability and failure modes.** Per-turn metering log, MCP tool invocation log, and the documented failure-mode handlers (subprocess crash, tool exception, quota exhaustion, disk full).
- **Milestone F — Single-host backups and `SessionBackupStore` interface.** Ships the interface in `finagent.agent.session_sync` plus a local-FS implementation. S3 stays out of scope.

### Test conventions used throughout this plan

- **Unit tests** — `pytest`, run by default, fast, no I/O outside in-memory SQLite. Live next to the code under `src/tests/<package>/`.
- **Property-based tests** — `hypothesis`, run by default. Each property is a separate sub-task annotated with the property number from the design and the requirement clause it validates (R14).
- **Integration tests** — `pytest`, run by default, may use a temp SQLite file and a stubbed ACP/MCP harness; no real `kiro-cli` subprocess. Live under `src/tests/integration/`.
- **LLM-based E2E tests** — `pytest` with `@pytest.mark.e2e`. The marker is already excluded by default in `src/pyproject.toml` (`addopts = "-m 'not e2e'"`). Each E2E test launches `kiro-cli acp --agent arth-test` with a temp DB and drives a real Claude turn. Kept few and meaningful (≈3–5 in total).
- **Optional marker.** Test sub-tasks postfixed with `*` MAY be skipped for a faster path to a working build. Implementation sub-tasks are never optional.

### Verification instructions

> **Do NOT run the full test suite (`pytest`) for verification.** The existing test suite includes LLM-dependent tests and tests for unrelated modules that may fail or hang without the proper environment. When verifying a task, run **only the specific test file(s) created or modified by that task**, e.g.:
>
> ```bash
> cd src && python -m pytest tests/storage/test_migration_property.py -v
> ```
>
> This keeps verification fast and avoids false negatives from unrelated test failures.

### Virtual environment

> All commands assume the project's virtual environment is activated. The venv lives at `src/.venv`:
>
> ```bash
> cd src
> source .venv/bin/activate        # macOS / Linux
> ```
>
> If the venv doesn't exist yet, create and install deps first:
>
> ```bash
> cd src
> python -m venv .venv
> source .venv/bin/activate
> pip install -e ".[dev]"
> ```

## Tasks

### Milestone A — Storage refactor and conversations schema

- [x] 1. Define SQLAlchemy ORM for the new conversation model
  - Rename the existing `Conversation` ORM class in `src/finagent/storage/models.py` to `Message` and remap it to a new `messages` table; keep the `metadata` column mapped to attribute `meta`.
  - Add a new `Conversation` ORM class (`conversations` table) with columns `id`, `user_id` (FK `users.id`), `acp_session_id` (nullable), `title` (nullable), `created_at`, `last_message_at` (nullable), `archived_at` (nullable).
  - Add `conversation_id` (FK `conversations.id`, nullable for the migration window only — non-null after backfill) to `Message`.
  - Add the indexes from the design: `idx_conversations_user(user_id, archived_at, last_message_at desc)` and `idx_messages_conversation(conversation_id, created_at)`.
  - Update `User.conversations` relationship to point at the new `Conversation` ORM and add `User.messages` for the renamed table.
  - _Validates: Requirement 3.1, 3.2, 3.4_

- [x] 2. Write Alembic migration `002_conversations.py`
  - Create the `conversations` table and its index.
  - Rename the existing `conversations` table to `messages` (or create `messages` and migrate rows — pick whichever is cleaner under all SQLAlchemy dialects supported by the project). Add `conversation_id INTEGER REFERENCES conversations(id)` to it.
  - Backfill: for every distinct `user_id` that already has rows in the messages table, insert one default `Conversation(user_id=user_id, title='Default')` and set `conversation_id` on every existing row of that user to the new conversation's id. Set `last_message_at` on the conversation to `MAX(created_at)` of that user's messages.
  - After backfill, alter `messages.conversation_id` to `NOT NULL`.
  - Provide a working `downgrade()` that reverses the schema changes (best-effort restore — accepts that backfill is lossy on the way down).
  - _Validates: Requirement 3.5, 3.6, 14.4_

- [x] 3.* Property test for the migration script
  - **Property 4: Migration preserves message count and order per user**
  - Use `hypothesis` to generate databases with N pre-existing users (1 ≤ N ≤ 10) where each user has 0–20 messages in the legacy table. Apply the migration. Assert: exactly N default Conversations exist for users with messages; for each user the per-user message count is preserved; `created_at` ordering of messages is preserved when listed by `conversation_id`.
  - **Validates: Requirement 14.4, 3.5, 3.6**

- [x] 4. Storage layer: `conversation_ops` module
  - In `src/finagent/storage/conversation_ops.py`, replace the legacy file's contents with the new conversation API: `create_conversation(user_id, title=None) -> Conversation`, `list_conversations(user_id, include_archived=False) -> list[Conversation]`, `get_conversation(conversation_id) -> Conversation | None`, `set_acp_session_id(conversation_id, acp_session_id) -> None`, `archive_conversation(conversation_id) -> None`, `touch_conversation(conversation_id) -> None` (sets `last_message_at`).
  - All functions go through `get_session()` and SQLAlchemy ORM. No raw SQL.
  - _Validates: Requirement 2.1, 2.2, 2.7, 3.4_

- [x] 5. Storage layer: `message_ops` module
  - Add `src/finagent/storage/message_ops.py` exposing: `save_message(conversation_id, role, content, meta=None) -> int`, `load_messages(conversation_id, limit=50) -> list[dict]` (returns chronological order), `last_messages_for_user(user_id, conversation_id, limit=N) -> list[dict]` for session-loss-recovery summarisation.
  - Re-export both modules' public symbols from `src/finagent/storage/__init__.py`.
  - Update every existing caller of the old `save_message(user_id, role, content, meta)` and `load_conversation(user_id, limit)` in `orchestrator/engine.py`, `api/chat.py`, and elsewhere to take a `conversation_id` instead — do this by introducing a temporary "active conversation" helper that resolves the current user's default conversation. The legacy regex path keeps working through this helper until cutover (Milestone D).
  - _Validates: Requirement 3.1, 3.2, 3.4_

- [x] 6.* Unit tests for conversation_ops and message_ops
  - Use an in-memory SQLite database fixture. Cover: create/list/get/archive round-trip, ownership scoping (a user only sees their own conversations), `acp_session_id` set/get, message save/load order, default conversation auto-creation helper.
  - _Validates: Requirement 2.1, 2.2, 2.5, 2.6, 2.7, 3.1, 3.2, 3.4_

- [x] 7.* Integration test: legacy regex chat path on the new schema
  - Spin up the FastAPI app with a temp SQLite, run `alembic upgrade head` against it, seed one user with three legacy messages, run the migration, then exercise the existing `/chat/stream` regex path with `ARTH_ACP_MODE` unset. Assert messages persist on the user's default conversation and that previously-saved messages remain ordered.
  - _Validates: Requirement 3.5, 3.6, 8.4 (preserving onboarding-card behaviour)_

- [x] 8. Checkpoint — Storage refactor is shippable on its own
  - Ensure all unit, property, and integration tests pass. Confirm `alembic upgrade head` and `alembic downgrade -1` both run cleanly against SQLite. Ask the user if questions arise.

### Milestone B — MCP server, HMAC envelope, agent-config installer

- [x] 9. Add `fastmcp` dependency and scaffold `finagent.mcp_server`
  - Add `fastmcp` to `src/pyproject.toml` dependencies (pinned).
  - Create `src/finagent/mcp_server/__init__.py`, `__main__.py` (boots a stdio FastMCP server and runs forever), `server.py` (the `FastMCP` instance and tool registration), and `context.py` (per-call context with `user_id` resolution and the HMAC verifier wired in).
  - `python -m finagent.mcp_server` MUST start without error and answer the standard MCP `tools/list` request with an empty list (real tools register in later tasks).
  - _Validates: Requirement 5.1, 13.3_

- [x] 10. Implement HMAC envelope signer and verifier
  - In `src/finagent/agent/hmac_envelope.py` (new) implement `sign(secret: bytes, payload: bytes) -> str` (returns `base64(hmac_sha256(secret, payload))`) and `verify(secret: bytes, payload: bytes, signature: str) -> bool` (constant-time compare).
  - Define the canonical envelope shape used on the wire: a JSON object `{"user_id": int, "conversation_id": int, "issued_at": int, "sig": str}` where `sig` covers the canonical JSON serialisation of the rest. Provide `make_envelope(secret, user_id, conversation_id) -> dict` and `verify_envelope(secret, envelope) -> int | None` (returns asserted `user_id` on success, `None` on failure).
  - Read `ARTH_MCP_SECRET` from environment at MCP-server boot; raise on missing/short secret. Never log the secret or the raw envelope.
  - _Validates: Requirement 6.2, 6.3, 6.5, 6.6, 15.3_

- [x] 11.* Property test: HMAC envelope sign/verify round-trip
  - **Property 1: HMAC sign-verify round-trip**
  - Hypothesis: for arbitrary `secret` (`bytes`, length 16–64), `user_id` (positive int), `conversation_id` (positive int), `issued_at` (epoch int): `verify_envelope(secret, make_envelope(secret, user_id, conversation_id))` returns `user_id`. Then mutate exactly one byte of the envelope's `sig`, payload, or the secret and assert `verify_envelope` returns `None`.
  - **Validates: Requirement 14.1, 6.5**

- [x] 12. MCP per-call context and `user_id` enforcement
  - In `mcp_server/context.py`, add a `resolve_call_context(envelope_arg, claimed_user_id_arg) -> CallContext` helper that every tool calls first thing. It MUST: read `ARTH_MCP_SECRET`, verify the envelope, assert `verified_user_id == claimed_user_id`, and produce a `CallContext` carrying `user_id`, `conversation_id`, and a logger pre-bound to those fields. On any failure return a structured MCP error and abort the tool body.
  - Provide a `@mcp_tool` decorator (or shared helper) that wraps tool bodies, invokes `resolve_call_context`, catches unhandled exceptions, and returns a structured error response (no traceback to caller).
  - _Validates: Requirement 6.2, 6.3, 6.4, 10.2_

- [x] 13.* Unit tests for `resolve_call_context` and the tool-wrapping decorator
  - Cover: valid envelope returns context; missing envelope rejected; wrong secret rejected; mismatched `user_id` rejected; unhandled exception inside the tool body produces a structured error and the process keeps running.
  - _Validates: Requirement 6.3, 6.4, 10.2_

- [x] 14. Implement the `goal_manage` MCP tool
  - File: `src/finagent/mcp_server/tools/goal_manage.py`. Single tool consolidating `actions/create_goal.py`, `actions/update_goal.py`, and `actions/link_asset_to_goal.py`. Parameters: `action: Literal["create","update","link","delete"]`, `goal_id` (when applicable), `goal_name`, `target_amount`, `target_date`, `current_cost`, `years_until`, `retirement_age`, `link_asset_type`, `link_asset_id`.
  - Body must lift the existing `actions/*.py` `execute()` logic verbatim — call into the same storage and goal-calculator helpers. Do NOT rewrite domain logic.
  - Return shape: `{"agent_summary": str, "ui_data": dict | None, "ui_component": str | None}` per Requirement 5.4.
  - Tool description: 3–4 sentences covering what/when/when-not/parameter semantics.
  - _Validates: Requirement 5.2, 5.3, 5.4, 5.7, 16.1 (CRUD consolidation)_

- [x] 15. Implement the `profile_collect` MCP tool
  - File: `src/finagent/mcp_server/tools/profile_collect.py`. Successor to `actions/collect_profile_data.py` and the LLM extraction inside `agents/onboarding.py::extract_profile_data`. Parameters: typed structured fields (e.g. `profile_fields: dict`, `assets: list[dict]`, `loans: list[dict]`, `card_type: str`).
  - Tool body MUST NOT call any LLM (R16 #5). It accepts already-structured data the agent supplies and persists via `apply_extractions`-equivalent logic that lives in `finagent.storage` (move the structural helpers out of `agents/onboarding.py` and into `finagent.storage` as part of this task; the LLM-call function `extract_profile_data` itself stays in place — it is removed in Milestone D).
  - _Validates: Requirement 5.3, 5.5, 16.1, 16.5_

- [x] 16. Implement the `mf_analyze` MCP tool
  - File: `src/finagent/mcp_server/tools/mf_analyze.py`. Single tool consolidating `actions/get_fund_details.py`, `actions/fund_performance.py`, `actions/fund_risk.py`, `actions/fund_stress_test.py`, `actions/fund_sip_simulate.py`, AND the `MFAgent.analyze` / `MFAgent.deep_dive` LLM-narrated paths. Parameters: `match: str` (scheme keyword), optional `aspects: list[Literal["performance","risk","stress","sip_sim","details"]]` (default: `["details"]`).
  - Tool body MUST NOT call any LLM (R16 #3, #5). Returns deterministic stats and a structured `agent_summary`. Narration for the user is produced by the ACP agent reading `agent_summary`, not inside this tool.
  - Reuse `analytics.nav_history.NAVHistoryEngine` and the existing fund-matching logic.
  - _Validates: Requirement 5.3, 5.4, 5.6, 16.3, 16.5_

- [x] 17. Implement the `insurance_search` MCP tool
  - File: `src/finagent/mcp_server/tools/insurance_search.py`. Successor to `actions/search_term_insurance.py`, with parameters scoped for future expansion: `type: Literal["term","health"]` (only `term` is implemented in this milestone), `cover_amount: int`, `budget_monthly: int | None`, `age: int | None`. Other types return a structured "not yet supported" error.
  - Lifts the existing search logic verbatim. No LLM call.
  - _Validates: Requirement 5.3, 5.4, 16.5_

- [x] 18. Wire all four tools into `server.py` and register an HMAC envelope arg on every call
  - In `mcp_server/server.py` register each tool with FastMCP, ensuring every tool's signature includes `envelope: dict` and `user_id: int` arguments at the boundary (the agent supplies them; the MCP server verifies them via the wrapping decorator).
  - Confirm `python -m finagent.mcp_server` advertises exactly the four tools on `tools/list`.
  - _Validates: Requirement 5.1, 5.2, 6.2, 6.3_

- [x] 19.* Unit tests for each MCP tool body
  - For each of `goal_manage`, `profile_collect`, `mf_analyze`, `insurance_search`: in-process pytest that constructs a temp SQLite, signs a valid envelope, invokes the tool's underlying handler function directly (bypassing FastMCP transport but exercising the wrapping decorator), and asserts the persisted state in storage matches the design's response shape.
  - _Validates: Requirement 5.3, 5.4, 6.2, 6.3, 6.4, 16.1, 16.3, 16.5_

- [x] 20.* Integration test: MCP boot → `tools/list` → tool call → DB write
  - Spin up `python -m finagent.mcp_server` as a subprocess in a pytest fixture (with `ARTH_DB_PATH` and `ARTH_MCP_SECRET` set to test values). Speak the JSON-RPC `initialize` and `tools/list` calls over stdio, then call `tools/call` for `goal_manage(action="create", ...)` with a valid envelope. Assert the goal lands in the temp DB.
  - _Validates: Requirement 5.1, 5.3, 5.4, 6.2, 6.3, 13.3_

- [x] 21. Implement `scripts/install_arth_agent.py`
  - Idempotent installer: ensures `~/.kiro/agents/arth.json` exists with the design's contents (absolute Python path, `python -m finagent.mcp_server`, `ARTH_DB_PATH`, `ARTH_MCP_SECRET`, no built-in tools, model pinned to `claude-sonnet-4.6`, `allowedTools: ["@arth-tools"]`).
  - Also installs `~/.kiro/agents/arth-test.json` — same structure but pointing to a temp DB path resolved at install time, used by E2E tests. Re-running the installer with no changes MUST exit zero without writing.
  - Update `scripts/setup-beta.sh` and `scripts/update-beta.sh` to call the installer after deps install.
  - _Validates: Requirement 13.1, 13.2, 13.3, 13.4_

- [x] 22.* Unit tests for `install_arth_agent.py`
  - Cover: writes a fresh `arth.json` when none exists; leaves an already-correct file untouched; rewrites a stale file (different path/secret) on re-run; refuses to write outside `~/.kiro/agents/`.
  - _Validates: Requirement 13.1, 13.2_

- [x] 23.* LLM E2E test: `kiro-cli acp --agent arth-test` calls each MCP tool
  - Marked `@pytest.mark.e2e` (skipped by default; runnable via `pytest -m e2e`). One test that drives a single ACP turn through `kiro-cli acp --agent arth-test` against a temp DB (installed by `install_arth_agent.py` with `ARTH_DB_PATH` pointing at the tmp file). The prompt instructs the agent to create a goal via `goal_manage`. Asserts the goal lands in the temp DB and the turn ends with `stopReason: "end_turn"`.
  - _Validates: Requirement 1.1, 1.2, 1.4, 5.1, 5.4, 6.2, 6.3, 13.1, 13.3_

- [x] 24. Checkpoint — MCP server is shippable on its own
  - Ensure all unit, property, and integration tests pass. Run the E2E test manually with `pytest -m e2e`. Ask the user if questions arise.

### Milestone C — ACP runtime, conversation routing, prompt builder, event translator

- [x] 25. Scaffold `finagent.agent` subpackage
  - Create `src/finagent/agent/{__init__.py, acp_manager.py, conversation.py, event_translator.py, prompt_builder.py}`. `hmac_envelope.py` already lives here from Milestone B.
  - Empty stubs only; later tasks fill them in.
  - _Validates: Requirement 1.1, 1.4, 4.1, 7.1_

- [x] 26. Implement `PromptBuilder.build`
  - File: `agent/prompt_builder.py`. `build(user_id, conversation_id, user_text) -> str` returns `f"<context>\n<profile>{profile_json}</profile>\n</context>\n\nUser: {user_text}"`.
  - Reads profile, goals, holdings, snapshot via the storage layer at request time; does not cache across turns. The wrapper is rebuilt fresh every call.
  - Also expose `parse(wrapped: str) -> dict` returning `{"profile": ..., "user_text": ...}` so the round-trip property test below can run. Parse is lenient on whitespace and tolerates an absent snapshot.
  - _Validates: Requirement 4.1, 4.2, 4.3, 14.3_

- [x] 27.* Property test: prompt builder round-trip
  - **Property 3: Prompt builder is invertible on system-controlled inputs**
  - Hypothesis: for arbitrary `profile: dict[str, str]` (small alphabets, no `<` or `>` in values to keep parsing well-defined) and `user_text: str` (printable, no `<context>` substring), `parse(build(profile_in_db=profile, user_text=user_text))` returns a result whose embedded `profile` and `user_text` equal the inputs.
  - **Validates: Requirement 14.3, 4.1**

- [x] 28. Implement `EventTranslator`
  - File: `agent/event_translator.py`. Async generator `translate(acp_events) -> AsyncIterator[str]` mapping ACP `session/update` events to the legacy SSE vocabulary (`[ACTION_STATUS] ...`, `[ACTION:component] {json}`, plain text, `[DONE]`).
  - Mapping rules (from R7):
    - `agent_message_chunk` → emit the chunk's text content as a plain SSE text event.
    - Tool result with `ui_component` and `ui_data` → emit `[ACTION:{ui_component}] {json(ui_data)}`.
    - `tool_call` / `tool_call_update` with a status message → emit `[ACTION_STATUS] ...`.
    - `stopReason: "end_turn"` → emit `[DONE]`.
  - Strip `ui_data` from any tool result before forwarding to the model context (R5 #5) — but emitting it to the SSE stream is fine.
  - _Validates: Requirement 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 5.5_

- [x] 29.* Property test: event translator preserves order and ends with `[DONE]`
  - **Property 2: Event translator ordering invariant**
  - Hypothesis: generate arbitrary valid sequences of ACP events ending in an `end_turn` result. Translate them. Assert: (a) the output ends with `[DONE]`, (b) every `agent_message_chunk` text appears in the SSE output in the original order, (c) no `[DONE]` appears before the final position.
  - **Validates: Requirement 14.2, 7.5, 7.6**

- [x] 30.* Unit tests for `EventTranslator` mapping rules
  - Cover one explicit example per rule in R7 (`agent_message_chunk`, tool result with UI component, `tool_call_update` status, `end_turn`). One test confirms `ui_data` does not leak back into the text content fed to the model.
  - _Validates: Requirement 7.1, 7.2, 7.3, 7.4, 7.5, 5.5_

- [x] 31. Implement `ACPManager`
  - File: `agent/acp_manager.py`. One `ACPManager` per FastAPI worker. Owns one long-running `kiro-cli acp --agent arth` subprocess (spawned with stable `cwd` per R12 #2 and `ARTH_MCP_SECRET` injected into env per R6 #6).
  - Methods: `ensure_started()` (idempotent — spawns subprocess if not running, runs the ACP `initialize` handshake), `new_session() -> str`, `load_session(session_id) -> bool`, `prompt(session_id, wrapped_text) -> AsyncIterator[ACPEvent]`, `shutdown()`.
  - In-memory `sessionId → SessionState` map. JSON-RPC framing on stdio. Concurrency model: a single writer task drains writes from an `asyncio.Queue`; each open session has its own per-event `asyncio.Queue` populated by a single reader task that demuxes by `sessionId`.
  - Failure handling: on EOF / non-zero subprocess exit, mark all in-flight sessions as needing reload, raise an exception to in-flight `prompt()` callers, and let the next `ensure_started()` respawn.
  - _Validates: Requirement 1.1, 1.2, 1.4, 9.1, 10.1_

- [x] 32. Implement `ConversationRouter`
  - File: `agent/conversation.py`. `class ConversationRouter` taking an `ACPManager`. `get_or_create_session(conversation_id, user_id) -> str`: looks up `conversations.acp_session_id` via the storage layer; if `NULL`, calls `ACPManager.new_session()` and persists the result; otherwise calls `ACPManager.load_session(session_id)`.
  - Session-loss recovery: if `load_session` returns false (the kiro-cli session file was lost or its format changed), call `new_session`, persist the new id, optionally inject the last N messages from `messages` via `last_messages_for_user` into the next prompt as `<earlier_turns>...</earlier_turns>`, and yield a non-blocking `[ACTION_STATUS] Started a fresh session for this conversation.` SSE event before the user's turn.
  - Ownership check: every entry point asserts `conversation.user_id == authenticated_user_id` before contacting `ACPManager`.
  - _Validates: Requirement 2.3, 2.4, 2.5, 2.6, 9.1, 9.2, 9.3, 9.5_

- [x] 33.* Unit tests for `ConversationRouter`
  - Mock `ACPManager`. Cover: first turn creates a new session and persists `acp_session_id`; subsequent turns reuse it; `load_session` returning false triggers `new_session` and persists the new id; ownership check rejects cross-user requests; the soft notice is emitted on session-loss recovery.
  - _Validates: Requirement 2.3, 2.4, 2.6, 9.1, 9.2, 9.3_

- [x] 34.* Integration test: FastAPI → ACPManager → mocked kiro-cli subprocess → SSE
  - Replace the real `kiro-cli` subprocess with a Python harness that speaks the JSON-RPC ACP protocol, returning a canned event stream (one `tool_call`, one `tool_call_update` with `ui_component`, two `agent_message_chunk`s, then `end_turn`).
  - Drive the new `/chat/stream` (gated by `ARTH_ACP_MODE=1` for now) with a real authenticated request and a freshly-created conversation. Assert: the SSE response contains the right `[ACTION:...]` event, two text chunks in order, then `[DONE]`; the user message and assistant message and tool call all land in the `messages` table.
  - _Validates: Requirement 1.1, 1.2, 1.4, 2.3, 2.4, 3.1, 3.2, 4.1, 4.3, 7.1, 7.5, 7.6_

- [x] 35. Add `/conversations` and dev-mode `/chat/stream` ACP path
  - In `src/finagent/api/`, add a new `conversations.py` router exposing `GET /conversations` (list, excluding archived by default), `POST /conversations` (create), `POST /conversations/{id}/archive`. Every route resolves `user_id` via the same `require_auth`/`DEV_MODE` cookie path used by the rest of the API and rejects requests targeting another user's conversation with 403 (no contact with kiro-cli for unauthorised requests).
  - In `api/chat.py`, behind `if os.environ.get("ARTH_ACP_MODE") == "1":`, add the new ACP-driven flow: persist user message, build prompt via `PromptBuilder`, get-or-create session via `ConversationRouter`, stream events via `ACPManager`, translate via `EventTranslator`, persist assistant message and tool calls on `end_turn`. Without the flag, the legacy regex path keeps running.
  - _Validates: Requirement 2.1, 2.2, 2.6, 2.7, 3.1, 3.2, 4.1, 4.3, 7.1, 7.5, 7.6, 6.1_

- [x] 36.* Unit tests for `/conversations` routes
  - Cover: list/create/archive, ownership rejection with 403, archived conversations excluded by default.
  - _Validates: Requirement 2.1, 2.2, 2.6, 2.7, 6.1_

- [x] 37.* LLM E2E test: full chat turn through ACP behind `ARTH_ACP_MODE=1`
  - `@pytest.mark.e2e`. Boot a temp FastAPI app with `ARTH_ACP_MODE=1`, a temp SQLite, and `arth-test` agent installed. Authenticate via the dev-mode cookie. POST a real prompt to `/chat/stream` that should make the agent call `mf_analyze` once. Assert the SSE response is well-formed and ends with `[DONE]`, the user and assistant messages persist, and the tool call record exists.
  - _Validates: Requirement 1.1, 1.2, 1.4, 2.3, 2.4, 3.1, 3.2, 4.1, 7.1, 7.5, 7.6, 13.1_

- [x] 38. Checkpoint — ACP runtime works behind the dev switch
  - Ensure all unit, property, and integration tests pass. Verify the legacy regex path still works without the flag. Ask the user if questions arise.

### Milestone D — Cutover and removal of legacy LLM call sites

- [x] 39. Replace `/chat/stream` with the ACP path unconditionally
  - In `api/chat.py`, remove the `ARTH_ACP_MODE` branch and make the ACP flow the only path. `chat()` (non-stream POST `/chat`) now also routes through ACP. The legacy `handle_query` and `handle_query_stream` functions in `orchestrator/engine.py` are removed in the next task.
  - _Validates: Requirement 8.1_

- [x] 40. Delete the legacy regex action dispatch and the actions package
  - Delete `src/finagent/actions/` in its entirety, including `__init__.py`'s `ACTION_REGISTRY` auto-discovery and `get_tools_prompt()`.
  - Delete `_ACTION_RE`, `_OPTIONS_RE`, `_advisor_respond_stream`, `_advisor_respond`, `_parse_action_params`, `handle_query`, `handle_query_stream`, and `_is_mf_query` from `src/finagent/orchestrator/engine.py`. Whatever helpers remain (`_build_profile_context`, `_extraction_hint`) move to `agent/prompt_builder.py` and the file shrinks to a thin shim — or is deleted entirely if nothing remains in use.
  - _Validates: Requirement 8.2, 8.3_

- [x] 41. Remove `extract_profile_data` and its caller
  - Delete `agents/onboarding.py::extract_profile_data` and the `EXTRACTION_PROMPT` constant. Remove every call site (notably `_maybe_extract_and_update` in the now-deleted engine). The structural helper `apply_extractions`-equivalent already lives in `finagent.storage` (moved in task 15) — confirm nothing in production code path imports `agents.onboarding`.
  - Profile collection from chat is now performed exclusively by the agent calling `profile_collect` (R16 #1).
  - _Validates: Requirement 16.1, 11.2, 16.5_

- [x] 42. Remove `classify_intent` and its callers
  - Delete `src/finagent/orchestrator/router.py::classify_intent` and the entire `router.py` file if nothing else lives there. Remove every call site.
  - Intent routing is now implicit in tool descriptions registered on the MCP server (R16 #2).
  - _Validates: Requirement 16.2, 11.2_

- [x] 43. Remove `MFAgent.analyze` and `MFAgent.deep_dive` LLM calls
  - In `src/finagent/agents/mf.py`, delete the LLM-narration body of `analyze`, `analyze_stream`, and `deep_dive`. The deterministic computation methods (`_compute_analysis`, etc.) MAY remain if `mf_analyze` MCP tool already calls them; otherwise inline the deterministic logic into the tool. Remove every reference to `get_provider("reasoning")` from this module.
  - The `MFAgent` class itself MAY be deleted in this task if no caller remains — leave the file empty or remove it from `agents/__init__.py`.
  - _Validates: Requirement 16.3, 11.2, 16.5_

- [x] 44. Remove `generate_snapshot` from active dispatch
  - Delete `src/finagent/actions/generate_snapshot.py` (already covered by task 40) and any remaining import in the orchestrator. Do NOT remove the snapshot DB table or `save_snapshot` storage helper — only the active code path. R16 #4 is explicit that reintroducing snapshot is a deferred decision.
  - _Validates: Requirement 16.4, 8.5_

- [x] 45. Tighten "no production LLM call sites outside ACP" with a guard test
  - Add `src/tests/structure/test_no_legacy_llm_calls.py` (unit) that performs a static AST/grep check over `src/finagent` (excluding `src/finagent/llm/`, `src/finagent/mcp_server/`, and `src/tests/`) and asserts no module imports `finagent.llm.get_provider` or any `LLMProvider` subclass. The `llm` subpackage stays as dormant code per R11 #3, but no production caller may reference it.
  - _Validates: Requirement 11.1, 11.2, 11.3, 16.5_

- [ ] 46.* Unit/integration regression suite for the cutover
  - Re-run all Milestone A–C unit and integration tests against the cutover code (no `ARTH_ACP_MODE` flag, no `actions/`, no `extract_profile_data`, no `classify_intent`). Add one explicit test that confirms a goal-create chat turn still produces the same `[ACTION:goal_card]` SSE event the legacy path used to produce, so the UI parser keeps working unchanged (R7 #6).
  - _Validates: Requirement 7.6, 8.1, 8.2, 8.3, 8.4, 8.5, 11.1, 16.1, 16.2, 16.3, 16.4, 16.5_

- [ ] 47.* LLM E2E test: full cutover chat scenario
  - `@pytest.mark.e2e`. Boot the cutover FastAPI app (no flag) with `arth-test` and a temp DB. Authenticate via dev cookie. Drive a multi-turn conversation: turn 1 collects profile via `profile_collect`, turn 2 creates a goal via `goal_manage`, turn 3 asks an MF question that triggers `mf_analyze`. Assert the persisted state matches expectations and no production LLM call site outside ACP fired (verified by absence of `KiroCLIProvider` invocations in the logs).
  - _Validates: Requirement 1.1, 1.2, 1.4, 8.1, 11.1, 11.2, 16.1, 16.2, 16.3, 16.5_

- [ ] 48. Checkpoint — Cutover complete
  - Ensure all unit, property, integration, and structural tests pass. Run the cutover E2E test manually. Ask the user if questions arise.

### Milestone E — Observability and failure modes

- [ ] 49. Per-turn metering log
  - In `EventTranslator` (or `ACPManager`, whichever consumes `_kiro.dev/metadata`), record a single structured log entry per turn tagged with `conversation_id` and `user_id`, containing `meteringUsage`, `turnDurationMs`, and `contextUsagePercentage`.
  - Use `logging.getLogger("finagent")` with `extra={...}` so existing handlers pick it up. Never log the wrapped prompt or the HMAC secret/envelope (R15 #3).
  - _Validates: Requirement 11.4, 15.1, 15.3_

- [ ] 50. MCP tool invocation log
  - In the `@mcp_tool` wrapping decorator from task 12, log a single structured entry per call containing the tool name, `conversation_id`, `user_id`, and outcome (`"success"` or `{"error": code}`). Never log the raw envelope (R15 #3).
  - _Validates: Requirement 15.2, 15.3_

- [ ] 51. Subprocess crash and respawn handling
  - Implement the policy from R10 #1 in `ACPManager`: on EOF / non-zero exit during a turn, mark all in-flight sessions as needing reload, raise an exception to in-flight `prompt()` callers (so the API surfaces a user-visible error for the interrupted turn), and ensure the next `ensure_started()` respawns the subprocess. Add a single-flight lock around `ensure_started` so concurrent turns don't double-spawn.
  - _Validates: Requirement 10.1, 10.5_

- [ ] 52. Quota-exhaustion / auth error surfacing
  - When `kiro-cli` returns an authentication or quota error for a turn, the `/chat/stream` endpoint emits a `[ERROR] {category}` SSE event with a user-friendly category (`auth`, `quota`, etc.) and stops streaming. The Conversation is paused in the UI sense — no further turns are accepted until the operator clears the condition. Implementation: `ACPManager` surfaces a typed exception class; `chat.py` catches it and emits the SSE error frame.
  - _Validates: Requirement 10.3_

- [ ] 53. Disk-full handling for kiro-cli session writes
  - If the storage filesystem returns `ENOSPC` while kiro-cli writes session state, the `ACPManager` MUST detect the resulting subprocess error, emit an operator-visible alert (a logger.error with a stable code such as `"acp.session_write.enospc"`), and refuse to start new turns until cleared. Existing in-flight database transactions are left untouched (so SQLite stays consistent — R10 #4).
  - _Validates: Requirement 10.4, 10.5_

- [ ] 54.* Unit tests for failure-mode emitters
  - Cover: subprocess EOF triggers error to in-flight callers and marks sessions for reload; quota error class is surfaced as an `[ERROR] quota` SSE frame; ENOSPC log code is stable.
  - _Validates: Requirement 10.1, 10.3, 10.4, 10.5_

- [ ] 55.* Integration test: failure injection
  - Use the harness from task 34 with two scripted failures: (1) the harness exits unexpectedly mid-turn → assert `[ERROR]` SSE event and that the next turn auto-respawns; (2) the harness returns a quota error → assert the `[ERROR] quota` SSE frame and no message persistence for the failed turn.
  - _Validates: Requirement 10.1, 10.3, 10.5_

- [ ] 56.* LLM E2E test: realistic failure scenario
  - `@pytest.mark.e2e`. Use a deliberately-misconfigured agent config (wrong absolute Python path) so `kiro-cli` cannot start the MCP server. Drive one turn against `/chat/stream` and assert the user sees a meaningful `[ERROR]` SSE frame within ~30s, not a hang.
  - _Validates: Requirement 10.1, 10.3_

- [ ] 57. Add Arize Phoenix tracing to ACP runtime components
  - Apply the existing `@trace_chain` decorator (from `finagent.tracing.decorators`) to the key ACP code paths: `ACPManager.prompt`, `ConversationRouter.get_or_create_session`, `PromptBuilder.build`, and `EventTranslator.translate`.
  - Apply `@trace_llm` to the ACP subprocess turn (the `prompt()` method that drives `kiro-cli`) so each LLM turn appears as a span in Phoenix with input/output captured.
  - Add `openinference_span_kind="tool"` spans inside the `@mcp_tool` wrapping decorator (task 12) so each MCP tool invocation is visible in the Phoenix trace tree as a child of the LLM turn.
  - Ensure `conversation_id` and `user_id` are set as span attributes on all ACP spans for filtering in the Phoenix UI.
  - Use `phoenix.otel.using_attributes(session_id=...)` context manager (already used in `orchestrator`) to group all spans for a conversation under one Phoenix session.
  - No new dependencies — the existing optional `[tracing]` extra (`arize-phoenix-otel`, `openinference-semantic-conventions`, `opentelemetry-sdk`) covers everything. All tracing is gated behind `PHOENIX_ENABLED=1` and degrades gracefully when the package is not installed.
  - _Validates: Requirement 15.1 (per-turn observability), 11.4 (metering visibility)_

- [ ] 58. Checkpoint — Observability and failure modes wired
  - Ensure all unit and integration tests pass. Run the failure E2E test manually. Ask the user if questions arise.

### Milestone F — Single-host backups and `SessionBackupStore` interface

- [ ] 59. Define `SessionBackupStore` interface and local-FS implementation
  - File: `src/finagent/agent/session_sync.py`. `class SessionBackupStore(ABC)` with methods `upload(session_id) -> None`, `download(session_id) -> bool`, `delete(session_id) -> None`, `list_session_ids() -> set[str]`.
  - Default implementation `LocalFSStore` is a no-op that asserts the local files already live in `~/.kiro/sessions/cli/<session_id>.{json,jsonl}` (the working set IS the durable store on a single host). `upload` and `download` are no-ops that succeed iff the files exist locally; `delete` deletes them.
  - The `ACPManager` accepts an optional `SessionBackupStore` and on `session/load` 404 attempts `download(session_id)` before falling back to `new_session` (R9 #4).
  - The S3 implementation is explicitly NOT shipped in this milestone (R12 #4); the interface is in place so it can be added without touching `ACPManager` or `ConversationRouter`.
  - _Validates: Requirement 9.4, 12.3, 12.4_

- [ ] 60. Document `~/.kiro/sessions/cli/` as state, and pin `cwd`
  - Update `scripts/setup-beta.sh`, `scripts/update-beta.sh`, and a new `docs/runbook-acp-state.md` to document `~/.kiro/sessions/cli/` as a state directory that operators must include in routine backups alongside `data/finagent.db`. The runbook explicitly tells operators not to wipe the directory as part of a deploy.
  - In `ACPManager.ensure_started`, spawn `kiro-cli acp` with `cwd=` set to a deterministic stable path (resolve via env var `ARTH_KIRO_CWD`, defaulting to the FastAPI install dir or the workspace root in dev). Tests confirm the same `cwd` is used across restarts.
  - _Validates: Requirement 12.1, 12.2_

- [ ] 61.* Unit tests for `SessionBackupStore` and stable `cwd`
  - Cover: `LocalFSStore` `upload`/`download`/`delete` semantics on existing and missing files; `ACPManager` calls `download` before falling back to `new_session` on `load_session` miss; restart launches subprocess with the same `cwd`.
  - _Validates: Requirement 9.4, 12.1, 12.2, 12.3_

- [ ] 62.* Integration test: session-loss recovery via `LocalFSStore`
  - Drive the harness from task 34: create a session, simulate a kiro-cli "session not found" on `load_session`, assert `LocalFSStore.download` is called, the file restoration is attempted (a no-op for `LocalFSStore`), and the eventual `new_session` is persisted plus the soft `[ACTION_STATUS]` notice is emitted.
  - _Validates: Requirement 9.1, 9.2, 9.3, 9.4, 12.3_

- [ ] 63. Final checkpoint — Ensure all tests pass
  - Run the full suite (`pytest`) and the E2E suite (`pytest -m e2e`) end to end. Confirm all property tests pass on at least the default `--hypothesis-seed`. Confirm `alembic upgrade head` and `alembic downgrade -1` round-trip cleanly. Ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP. Implementation tasks are never optional.
- Each task references specific requirements clauses for traceability.
- Property tests validate the universal correctness invariants from R14 (HMAC sign/verify, event translator ordering, prompt builder round-trip, migration count preservation). Each property has its own sub-task placed close to the implementation it validates.
- Unit tests validate specific examples and edge cases; integration tests exercise multi-component flows without a real LLM; LLM E2E tests run real `kiro-cli acp --agent arth-test` turns and are kept few and meaningful per the cost discussion in the design.
- The legacy regex path keeps working through Milestone C and is removed in Milestone D — there is no parallel rollout shipped to production; the `ARTH_ACP_MODE` flag is a development-only switch deleted in task 39.

## Workflow completion

Implementation begins by opening this `tasks.md` and clicking "Start task" next to a task item. The user has indicated they will execute tasks one by one; this document is the spec authoring phase only.
