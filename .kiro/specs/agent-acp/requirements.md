# Requirements Document

## Introduction

This feature replaces Arth's regex-parsed `[ACTION: name(...)]` action system with native tool calling delivered through Kiro CLI's Agent Client Protocol (ACP) and an in-process MCP server that exposes Arth's domain operations. It also introduces multi-conversation support per user (each conversation backed by exactly one ACP session) and codifies a three-layer state model in which the application database — accessed through the existing storage layer — is the source of truth for chat history while ACP session files act as a cache.

The user-facing browser SSE event vocabulary (`[ACTION_STATUS]`, `[ACTION:component]`, text, `[DONE]`) is preserved by an event translator so existing UI keeps working.

This feature is delivered as a single cutover: when shipped, the legacy regex-based action dispatch path is removed and every chat turn flows through ACP. There is no parallel rollout, no feature flag, no per-tool toggle. The prior design draft contemplated a side-by-side migration; that approach has been dropped in favour of building the new path cleanly and removing the old one in the same change.

The cutover also removes every standalone LLM call site that exists today (profile-extraction extraction call, intent classifier, in-tool MF narration). After this milestone, every production LLM call lives inside the Kiro CLI ACP loop. Snapshot generation, which currently runs as a standalone LLM call, is **explicitly excluded from this milestone** to keep the new system a clean baseline; reintroducing it is a deferred decision.

Schema changes use Alembic so the migration runs against any SQLAlchemy-supported engine (SQLite today; Postgres available via the existing `postgres` extra). All chat-history reads and writes go through the storage layer rather than direct SQLite calls.

The detailed technical design is referenced from `design.md` (which includes `docs/agent-acp-design.md`). These requirements describe behaviour and quality attributes; the design owns the implementation approach; the tasks document (next phase) owns the breakdown of work.

Phase 0 (verifying the ACP wire format with `scripts/acp_probe.py`) is already complete and treated as a known capability.

## Glossary

- **Arth_System**: The complete Arth product — FastAPI web app, MCP server, agent runtime, and application database.
- **FastAPI_Server**: The user-facing web server (`python -m finagent`) that hosts the chat API, auth, dashboards, and the long-running ACP subprocess.
- **ACP_Manager**: The component that owns one long-running `kiro-cli acp` subprocess per FastAPI worker and multiplexes many ACP sessions over it via JSON-RPC.
- **Kiro_CLI**: The external `kiro-cli` binary running in ACP mode (`kiro-cli acp`). Owns the agent loop and inference. Treated as a black-box dependency.
- **ACP_Session**: A kiro-cli session identified by its `sessionId`; holds one conversation's working memory and append-only event log.
- **Conversation**: A persisted thread of messages between one user and the agent. Each Conversation is bound to exactly one ACP_Session over its lifetime and is owned by exactly one user.
- **Conversation_Router**: The component that maps a Conversation's identifier to its ACP_Session, creating a new ACP_Session on first use and persisting the returned identifier.
- **MCP_Server**: The single shared process spawned by Kiro_CLI that exposes Arth's domain operations as MCP tools (`finagent.mcp_server`).
- **MCP_Tool**: A single tool registered on the MCP_Server (e.g. `goal_manage`, `mf_analyze`, `profile_collect`).
- **HMAC_Envelope**: A signed payload accompanying every MCP tool invocation that authenticates the asserted `user_id` against `ARTH_MCP_SECRET`.
- **Event_Translator**: The component that converts ACP `session/update` events into the legacy browser SSE event vocabulary.
- **Prompt_Builder**: The component that assembles each per-turn `<context>{profile}</context>\n\nUser: {text}` payload from the latest application-database state read via the Storage_Layer.
- **Session_Backup_Store**: The interface (post-MVP) for replicating local ACP session files to durable object storage; the in-scope MVP exposes the interface but ships only the local-filesystem implementation.
- **Storage_Layer**: The package `finagent.storage` (with its SQLAlchemy models and operations modules) through which all persistent reads and writes flow. The underlying database engine is configurable (SQLite by default; Postgres via the existing `postgres` extra) and is opaque to callers above the Storage_Layer.
- **Migration_Script**: The Alembic migration (engine-agnostic — runs against any SQLAlchemy dialect supported by the project) that adds the `conversations` table, adds `conversation_id` to `messages`, and backfills a default conversation per existing user.
- **Legacy_LLM_Call_Sites**: The pre-existing standalone LLM call sites being removed in this milestone — `agents.onboarding.extract_profile_data`, `orchestrator.router.classify_intent`, and the LLM calls inside `agents.mf.MFAgent.analyze` / `MFAgent.deep_dive`.

## Requirements

### Requirement 1: Native tool dispatch via ACP

**User Story:** As a user, I want the assistant to invoke domain tools natively rather than emitting parseable text markers, so that tool calls are reliably typed, validated, and free of regex-induced bugs.

#### Acceptance Criteria

1. WHEN a user message is sent on a Conversation, THE Arth_System SHALL deliver the message to Kiro_CLI as an ACP `session/prompt` request and SHALL NOT parse `[ACTION: name(...)]` markers from the model's reply text.
2. WHEN Kiro_CLI emits an ACP `session/update` event of kind `tool_call`, THE Arth_System SHALL invoke the corresponding MCP_Tool with the typed arguments supplied by the model.
3. IF an MCP_Tool argument fails JSON Schema validation at the MCP_Server boundary, THEN THE MCP_Server SHALL return a structured tool error and SHALL NOT modify any persisted user data.
4. THE Arth_System SHALL run the multi-step agent loop (`tool_call` → `tool_call_update` → `agent_message_chunk` → … → `end_turn`) without hand-coded turn choreography.

### Requirement 2: Multi-conversation per user

**User Story:** As a user, I want to keep multiple parallel chat threads (e.g. "term insurance research", "should I prepay my loan?", "portfolio review"), so that I can switch topics without losing context for any of them.

#### Acceptance Criteria

1. THE Arth_System SHALL allow a single user to own zero or more non-archived Conversations concurrently.
2. WHEN a user creates a Conversation via the conversation API, THE Arth_System SHALL persist a new row in the `conversations` table owned by that user with `acp_session_id` initially unset.
3. WHEN a user sends the first message on a Conversation whose `acp_session_id` is unset, THE Conversation_Router SHALL call `session/new` on Kiro_CLI and SHALL persist the returned identifier to that Conversation's `acp_session_id`.
4. WHEN a user sends a subsequent message on a Conversation whose `acp_session_id` is set, THE Conversation_Router SHALL route the message to that ACP_Session by including the stored identifier in the JSON-RPC request.
5. WHILE two Conversations belonging to the same user are active, THE Arth_System SHALL keep their chat histories isolated such that a message in one Conversation never appears in another Conversation's prompt context.
6. IF a request targets a Conversation that the authenticated user does not own, THEN THE FastAPI_Server SHALL reject the request with an authorization error and SHALL NOT contact Kiro_CLI.
7. WHEN a user archives a Conversation, THE Arth_System SHALL set `archived_at` on the row and SHALL exclude that Conversation from the default conversation list.

### Requirement 3: Authoritative chat history in the storage layer

**User Story:** As an operator, I want chat history to live authoritatively in the application database, accessed through the storage layer, so that backups, audits, and Kiro_CLI format upgrades cannot lose user data and so that the choice of database engine remains a deployment decision.

#### Acceptance Criteria

1. WHEN a user message is accepted on a Conversation, THE Arth_System SHALL persist the clean (unwrapped) user text to the `messages` table via the Storage_Layer keyed by `conversation_id` before sending it to Kiro_CLI.
2. WHEN Kiro_CLI emits `end_turn` for a Conversation, THE Arth_System SHALL persist the assistant's final message and any executed tool-call records to the `messages` table via the Storage_Layer for that `conversation_id`.
3. THE Arth_System SHALL NOT read from Kiro_CLI's `~/.kiro/sessions/cli/` files for any application logic concerning displayed history, conversation listing, or auditing.
4. THE Arth_System SHALL access the `conversations` and `messages` tables exclusively through the Storage_Layer (`finagent.storage`) and SHALL NOT issue raw SQL or direct SQLite/Postgres driver calls from the FastAPI_Server, ACP_Manager, Conversation_Router, MCP_Server, or MCP_Tools.
5. THE Migration_Script SHALL create a default Conversation for every existing user that has prior messages and SHALL set `conversation_id` on each pre-existing row in the `messages` table to that user's default Conversation.
6. WHEN the Migration_Script completes against any SQLAlchemy-supported engine in scope (SQLite or Postgres), THE Arth_System SHALL ensure every row in the `messages` table has a non-null `conversation_id` referencing a row in the `conversations` table.

### Requirement 4: Per-turn prompt construction with shared base context

**User Story:** As a user, I want each of my conversations to see my latest profile, goals, and holdings, so that advice in one thread reflects data I added in another.

#### Acceptance Criteria

1. WHEN preparing each `session/prompt` for a Conversation, THE Prompt_Builder SHALL construct a payload of the form `<context>{profile}</context>\n\nUser: {user_text}` using the current application-database state at request time.
2. THE Prompt_Builder SHALL read profile, goals, and holdings via the Storage_Layer at request time and SHALL NOT cache them across turns.
3. THE Arth_System SHALL persist only the clean `user_text` to the `messages` table and SHALL NOT persist the wrapped form to the `messages` table.

### Requirement 5: MCP server as the single tool surface

**User Story:** As a developer, I want one shared MCP server that exposes domain tools backed by existing Arth code, so that I do not duplicate domain logic and can add tools without touching the agent runtime.

#### Acceptance Criteria

1. THE MCP_Server SHALL run as a single process spawned by Kiro_CLI per FastAPI worker and SHALL serve all Conversations in that worker.
2. THE MCP_Server SHALL register every MCP_Tool with a description that states what the tool does, when to use the tool, when not to use the tool, and the meaning of each parameter.
3. THE MCP_Server SHALL implement each MCP_Tool by calling existing functions in `finagent.storage`, `finagent.analytics`, and `finagent.connectors` and SHALL NOT duplicate domain logic inside `finagent.mcp_server`.
4. WHEN an MCP_Tool returns a result, THE MCP_Tool SHALL return a structured object containing an `agent_summary` field for the model, an optional `ui_data` field for the browser, and an optional `ui_component` field naming the renderer.
5. THE Arth_System SHALL forward only the `agent_summary` portion of an MCP_Tool result to Kiro_CLI as the tool result and SHALL NOT include `ui_data` in any subsequent prompt context.
6. WHERE an MCP_Tool exposes multiple related read aspects, THE MCP_Tool SHALL accept an `aspects` parameter that selects among them rather than being split into sibling tools.
7. WHERE an MCP_Tool performs CRUD on a single domain entity, THE MCP_Tool SHALL accept an `action` parameter (one of `create`, `update`, `link`, `delete` as applicable) rather than being split into sibling tools.

### Requirement 6: Per-call user authentication for MCP tools

**User Story:** As a user, I want absolute certainty that one user's data cannot leak into another user's conversation through a hallucinated tool call, so that running a single shared MCP server is safe.

#### Acceptance Criteria

1. THE FastAPI_Server SHALL resolve an authenticated `user_id` (via Google OAuth or, when `DEV_MODE=1`, via the dev-mode session cookie) for every `/chat/stream` and `/conversations/*` request and SHALL reject the request before contacting Kiro_CLI if no `user_id` can be resolved.
2. WHEN an MCP_Tool is invoked, THE MCP_Tool SHALL accept a `user_id` argument and an HMAC_Envelope signed with `ARTH_MCP_SECRET`.
3. IF an MCP_Tool is invoked with a missing, malformed, or invalid HMAC_Envelope, THEN THE MCP_Server SHALL reject the call with an authorization error and SHALL NOT read or write any user data.
4. IF the `user_id` claimed in the HMAC_Envelope does not match the `user_id` authenticated at the FastAPI_Server for the Conversation owning the turn, THEN THE MCP_Server SHALL reject the call with an authorization error.
5. FOR ALL valid HMAC_Envelopes produced by the FastAPI_Server's signer with secret `s`, the MCP_Server's verifier with the same secret `s` SHALL accept the envelope, and FOR ALL envelopes whose payload, signature, or secret has been altered, the verifier SHALL reject the envelope (sign-verify round-trip).
6. THE Arth_System SHALL load `ARTH_MCP_SECRET` from environment variables only and SHALL NOT persist the secret to the database or to log output.

### Requirement 7: Backwards-compatible browser streaming contract

**User Story:** As a frontend developer, I want the existing chat UI to keep working without changes during the migration, so that backend rework does not block on a UI rewrite.

#### Acceptance Criteria

1. THE Event_Translator SHALL convert each ACP `session/update` event into a sequence of SSE events drawn from the legacy vocabulary `[ACTION_STATUS] ...`, `[ACTION:component] {json}`, plain text chunks, and `[DONE]`.
2. WHEN Kiro_CLI emits an `agent_message_chunk` event, THE Event_Translator SHALL emit the chunk's text content as a plain SSE text event.
3. WHEN an MCP_Tool returns a result with a `ui_component` and `ui_data`, THE Event_Translator SHALL emit a single SSE event of the form `[ACTION:{ui_component}] {json(ui_data)}`.
4. WHEN Kiro_CLI emits a `tool_call` or `tool_call_update` event whose tool exposes a status message, THE Event_Translator SHALL emit a corresponding `[ACTION_STATUS] ...` SSE event.
5. WHEN Kiro_CLI returns `stopReason: "end_turn"` for the current turn, THE Event_Translator SHALL emit the SSE terminator `[DONE]`.
6. FOR ALL valid sequences of ACP `session/update` events that the Event_Translator processes, the resulting SSE event sequence SHALL be parseable by the existing UI parser without modification (translator output conforms to the legacy grammar).

### Requirement 8: Cutover to the ACP path

**User Story:** As the Arth team, I want this feature to ship as a clean cutover with the legacy regex action path removed, so that there is one chat code path in production and no parallel-rollout complexity to maintain.

#### Acceptance Criteria

1. WHEN this feature ships, THE Arth_System SHALL route every `/chat/stream` request through the ACP_Manager.
2. WHEN this feature ships, THE Arth_System SHALL contain no regex-based dispatch of `[ACTION: name(...)]` markers from model output.
3. WHEN this feature ships, THE Arth_System SHALL no longer contain `src/finagent/actions/`, its auto-discovery registry, or any callers of either.
4. THE Arth_System SHALL keep the existing onboarding-card POST endpoints unchanged.
5. THE Arth_System SHALL preserve user-visible behaviour for the chat capabilities scoped into this milestone (goal create/update/link, profile collection, mutual-fund analysis, term-insurance search) such that each of those capabilities remains reachable through the ACP path after cutover. Snapshot generation is explicitly out of scope for this milestone.

### Requirement 9: Session-loss recovery

**User Story:** As a user returning the next day, I want my old conversation to keep working even if Kiro_CLI lost its local session file, so that I never see broken threads.

#### Acceptance Criteria

1. WHEN the ACP_Manager calls `session/load` for a Conversation's persisted `acp_session_id` and Kiro_CLI returns a not-found error, THE ACP_Manager SHALL call `session/new` and SHALL persist the new identifier to that Conversation's `acp_session_id`.
2. WHEN session-loss recovery occurs, THE Arth_System SHALL surface a non-blocking notice to the user indicating that a fresh session was started for the Conversation.
3. WHEN session-loss recovery occurs, THE Arth_System SHALL continue serving the user's pending turn against the freshly created ACP_Session.
4. IF the FastAPI worker is configured with a Session_Backup_Store implementation that has the lost session's files, THEN THE Arth_System SHALL restore the files locally before falling back to `session/new`.
5. THE Arth_System SHALL NOT delete or modify rows in the `messages` table during session-loss recovery.

### Requirement 10: Failure-mode handling

**User Story:** As an operator, I want the system to fail gracefully on every documented failure mode, so that incidents have predictable user-facing behaviour and recoverable state.

#### Acceptance Criteria

1. IF the Kiro_CLI subprocess exits or its stdout stream closes unexpectedly during a turn, THEN THE ACP_Manager SHALL respawn the subprocess on the next request, SHALL mark in-flight ACP sessions as needing reload, and SHALL surface a user-visible error for the interrupted turn.
2. IF the MCP_Server raises an unhandled exception while executing an MCP_Tool, THEN THE MCP_Server SHALL return a structured tool error to Kiro_CLI and SHALL NOT terminate the process.
3. IF Kiro_CLI returns an authentication or quota-exhaustion error for a turn, THEN THE Arth_System SHALL pause the affected Conversation and SHALL surface a user-friendly error message identifying the failure class.
4. IF the local filesystem returns a no-space-left error while Kiro_CLI writes session state, THEN THE Arth_System SHALL emit an operator-visible alert and SHALL NOT corrupt rows in the SQLite database.
5. WHEN any failure mode aborts a turn, THE Arth_System SHALL leave the SQLite database in a consistent state such that the user's persisted message history reflects every turn that completed `end_turn` and excludes any that did not.

### Requirement 11: All inference flows through Kiro CLI's ACP loop

**User Story:** As the Arth team, I want every LLM call in production to flow through the Kiro CLI ACP agent, so that there is exactly one inference path to operate, observe, and pay for.

#### Acceptance Criteria

1. THE Arth_System SHALL route every chat-turn LLM inference through Kiro_CLI's ACP mode (`kiro-cli acp`).
2. WHEN this feature ships, THE Arth_System SHALL contain no production LLM call sites outside of Kiro_CLI's ACP loop.
3. THE Arth_System MAY retain the existing `LLMProvider` abstraction and its implementations as dormant code for possible future reintroduction; no production code path SHALL invoke it after this milestone.
4. WHEN Kiro_CLI emits the `_kiro.dev/metadata` event for a turn, THE Arth_System SHALL record the `meteringUsage` and `turnDurationMs` values associated with the originating Conversation.

### Requirement 12: Single-host session storage and backups

**User Story:** As an operator, I want ACP session files included in routine backups and treated as state, so that a restore of the host can resume conversations.

#### Acceptance Criteria

1. THE Arth_System SHALL document `~/.kiro/sessions/cli/` as a state directory that operators must include in backups alongside `data/finagent.db`.
2. THE Arth_System SHALL launch the Kiro_CLI subprocess with a stable working directory that does not change across deploys.
3. THE Arth_System SHALL expose the Session_Backup_Store interface in `finagent.agent.session_sync` such that an alternate implementation (e.g. an S3-backed sync) can be added without changes to the ACP_Manager or Conversation_Router.
4. THE Arth_System SHALL NOT require multi-host deployment, sticky sessions, or shared-filesystem storage in this milestone.

### Requirement 13: Setup and installability

**User Story:** As an operator, I want one idempotent script to install the agent configuration and verify the MCP server is reachable, so that local dev and beta deploys do not require manual edits to `~/.kiro/agents/arth.json`.

#### Acceptance Criteria

1. WHEN the installer script `scripts/install_arth_agent.py` is executed, THE installer SHALL ensure `~/.kiro/agents/arth.json` exists with a configuration that points to `python -m finagent.mcp_server` using an absolute Python path.
2. WHEN the installer script runs and `~/.kiro/agents/arth.json` already exists with the correct configuration, THE installer SHALL exit successfully without modifying the file.
3. THE Arth_System SHALL provide both run modes from one package: `python -m finagent` for the FastAPI app and `python -m finagent.mcp_server` for the MCP server.
4. THE Arth_System SHALL configure the MCP_Server's database path via the `ARTH_DB_PATH` environment variable and SHALL configure its HMAC secret via `ARTH_MCP_SECRET`.

### Requirement 14: Tool-correctness round-trips for parsers and serializers

**User Story:** As a developer, I want the data-translation boundaries (HMAC envelope and ACP-event-to-SSE translator) covered by round-trip properties, so that subtle format bugs are caught before they reach users.

#### Acceptance Criteria

1. THE HMAC_Envelope signer SHALL produce envelopes that the verifier accepts when the secret and payload match, and SHALL produce envelopes that the verifier rejects when the secret or payload differ (sign/verify round-trip).
2. THE Event_Translator SHALL produce SSE event sequences whose ordering corresponds to the ordering of the input ACP events such that for any input ACP sequence ending in `end_turn`, the output SSE sequence ends with `[DONE]` and contains every translated text chunk in original order.
3. THE Prompt_Builder SHALL build wrapped prompts whose embedded profile, snapshot, and user text are individually recoverable from the wrapped form (a parse function inverts the build function for the test inputs the system controls).
4. WHEN the Migration_Script runs against a database containing N pre-existing user accounts with prior messages, THE Migration_Script SHALL produce exactly N default Conversations and SHALL preserve the count and ordering of messages per user.

### Requirement 15: Observability

**User Story:** As an operator investigating an incident, I want per-turn cost, duration, and tool-use traces, so that I can debug user-reported issues without re-running the conversation.

#### Acceptance Criteria

1. WHEN Kiro_CLI emits `_kiro.dev/metadata` for a turn, THE Arth_System SHALL log an entry tagged with the originating `conversation_id` and `user_id` containing `meteringUsage`, `turnDurationMs`, and `contextUsagePercentage`.
2. WHEN an MCP_Tool is invoked, THE MCP_Server SHALL log an entry containing the tool name, the `conversation_id`, the `user_id`, and the outcome (success or structured error).
3. THE Arth_System SHALL NOT log the raw HMAC_Envelope, the `ARTH_MCP_SECRET`, or the wrapped prompt text containing the user's profile fields.

### Requirement 16: Migration of legacy LLM call sites

**User Story:** As a developer, I want every legacy standalone LLM call site removed in this milestone, so that the new system has exactly one inference loop (the ACP agent) and no shadow LLM calls drifting out of date with it.

#### Acceptance Criteria

1. WHEN this feature ships, `agents.onboarding.extract_profile_data` and its caller SHALL be removed; profile data extraction from chat messages SHALL be performed by a `profile_collect` MCP_Tool that the agent invokes when the user volunteers financial data.
2. WHEN this feature ships, `orchestrator.router.classify_intent` and its callers SHALL be removed; routing of user intent SHALL be performed implicitly by the agent based on tool descriptions registered on the MCP_Server.
3. WHEN this feature ships, the LLM calls inside `agents.mf.MFAgent.analyze` and `MFAgent.deep_dive` SHALL be removed; mutual-fund analysis content currently produced by those methods SHALL be available through an `mf_analyze` MCP_Tool that returns deterministic stats and a structured `agent_summary`, with narration produced by the ACP agent rather than by an LLM call inside the tool body.
4. WHEN this feature ships, snapshot generation SHALL be excluded from production code paths; the `generate_snapshot` action and any callers SHALL be removed from the active dispatch path. (Reintroducing snapshot is a deferred decision out of scope for this milestone.)
5. WHEN this feature ships, the only production LLM call sites SHALL be inside Kiro_CLI's ACP loop. No MCP_Tool body SHALL make an LLM call in this milestone.
