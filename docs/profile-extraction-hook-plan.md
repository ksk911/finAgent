# Plan: Profile Extraction via stop Hook + FYI Context Diff

**Status:** Draft  
**Author:** Arth team  
**Date:** 2026-05-27

---

## Problem

Users often share financial data in chat ("I earn ₹1.5L/month") or fill the profile UI after starting a conversation. The main agent (Claude via ACP) only sees `user_id` + `name` + `currency` in its per-turn context — it has no automatic mechanism to detect and save profile data mentioned in chat, and no way to know when the UI profile was updated mid-conversation.

---

## Solution

Use kiro's **`stop` hook** (fires after the agent finishes responding — zero latency impact on the user) to run a cheap LLM (Gemini Flash) on the completed turn. The hook:

1. Reads the last user message from the DB
2. Runs Gemini Flash extraction — fires after the agent already responded, so no blocking
3. Saves any extracted data to DB
4. On the **next turn**, `chat.py` detects the context hash change and prepends a `<fyi>` block with only the changed fields

The main agent sees the diff on the next turn, acknowledges it lightly, and does not re-save.

---

## Architecture

```
Turn N:   User says "I earn ₹1.5L/month"
          → Main agent responds immediately (no hook blocking)
          → stop hook fires AFTER response completes
          → Gemini Flash extracts {monthly_income: 150000}
          → Saves to DB → context hash invalidated

Turn N+1: User asks anything
          → chat.py detects hash change
          → Computes diff vs last known context
          → Prepends to prompt:
              <fyi>Profile updated: monthly_income=₹1,50,000</fyi>
              <context><profile>{...updated profile...}</profile></context>
          → Main agent sees delta, acknowledges lightly ("Noted your income")
          → Does not call profile_collect for same fields
```

---

## Files

### New files

| File | Purpose |
|------|---------|
| `scripts/profile_extract_hook.py` | Hook script — reads last user message, runs Gemini Flash, saves diff to DB |

### Modified files

| File | Change | Side effects |
|------|--------|-------------|
| `agent/arth/agent.json` | Add `hooks.stop` pointing to the script | `_substitute()` in installer resolves `__PYTHON_PATH__`, `__AGENT_DIR__`, `__DB_PATH__` automatically |
| `agent/arth-test/agent.json` | Same hook (mirror) | Same |
| `agent/arth/soul.md` | Add instruction: if `<fyi>` block in context, acknowledge saved fields lightly, do not call `profile_collect` for same fields | Prevents double-save |
| `agent/arth-test/soul.md` | Same instruction (mirror) | Same |
| `src/finagent/api/chat.py` | When context hash differs, prepend `<fyi>Profile updated: {diff_summary}</fyi>` before the fresh context block | Adds ~5ms for diff computation; diff is a simple dict comparison |

### Files NOT touched

| File | Why |
|------|-----|
| `src/finagent/kiro/prompt_builder.py` | No change to how context is built |
| `src/finagent/kiro/conversation.py` | No session lifecycle change |
| `src/finagent/storage/profile_extraction_ops.py` | Used as-is by the hook script |
| `src/finagent/mcp_server/tools/profile_collect.py` | Hook calls `apply_extractions` directly, bypasses MCP |
| `src/finagent/storage/conversation_ops.py` | `set_context_hash` already exists, no change needed |

---

## Hook script: `scripts/profile_extract_hook.py`

```
Trigger:  stop hook — fires after agent finishes responding each turn
Input:    stdin JSON — {hook_event_name, assistant_response, cwd}
          ARTH_DB_PATH env var — path to SQLite DB
          ARTH_USER_ID env var — user_id for this session
Output:   stdout — empty (stop hook output is not injected into context)
          stderr — logged to data/hook.log
Exit:     Always 0 — hook failure must never affect the user
```

Since the `stop` hook only receives `assistant_response`, the user's last message is retrieved from the DB (most recent user message for this user).

### Extraction prompt (Gemini Flash)

```
Extract financial data the user stated about THEMSELVES.
Return JSON only. Return {} if nothing financial or confidence < 0.8.

Extractable fields:
  monthly_income, monthly_expenses, age, name, city, occupation,
  term_life_cover, health_cover, risk_appetite (low/medium/high),
  epf_balance, ppf_balance, nps_balance

Rules:
- Only extract data about the user, not about others
- Only extract if confidence > 0.8
- Return {} if ambiguous

Message: "{last_user_message}"
```

### Diff logic

```python
before = snapshot_profile(user_id)      # read current profile
apply_extractions(user_id, extracted)   # save extracted data
after = snapshot_profile(user_id)       # read updated profile
diff = {k: v for k, v in after.items() if before.get(k) != v}
# context hash is now stale — next turn detects and injects <fyi>
```

---

## agent.json hook config

```json
"hooks": {
  "stop": [{
    "command": "__PYTHON_PATH__ __AGENT_DIR__/../../../scripts/profile_extract_hook.py",
    "timeout_ms": 10000
  }]
}
```

`__PYTHON_PATH__`, `__AGENT_DIR__`, and `__DB_PATH__` are resolved by `_substitute()` in `install_arth_agent.py` at install time. `ARTH_DB_PATH` is already in the `mcpServers.env` block and available to the hook via the process environment.

---

## How the main agent stays in the loop

### Turn N — agent responds, hook runs silently after

The `stop` hook fires after the agent's response. Gemini Flash extracts profile data from the user's last message, saves to DB. The context hash is now stale. No output to the agent on this turn — zero latency impact.

### Turn N+1 — FYI diff injected by chat.py

`chat.py` computes `sha1(build_context(user_id))`, detects hash mismatch, computes the diff, and prepends to the prompt:

```
<fyi>Profile updated since last turn: monthly_income=₹1,50,000</fyi>

<context><profile>{"user_id": 1, "name": "...", "monthly_income": 150000, ...}</profile></context>

User: what should I invest in?
```

The `<fyi>` tag signals background context — not something the user just said. The agent acknowledges lightly ("Noted your income of ₹1.5L") and moves on.

### FYI diff computation in `chat.py`

The existing hash-mismatch branch in `chat.py`:

```python
# Current (just prepends fresh context)
if conv and conv.context_hash != fresh_hash:
    wrapped_prompt = fresh_context + "\n\n" + wrapped_prompt
    set_context_hash(conversation_id, fresh_hash)
```

Updated to include diff:

```python
if conv and conv.context_hash != fresh_hash:
    diff_summary = _compute_context_diff(conv.context_hash, fresh_context)
    fyi = f"<fyi>Profile updated since last turn: {diff_summary}</fyi>\n\n" if diff_summary else ""
    wrapped_prompt = fyi + fresh_context + "\n\n" + wrapped_prompt
    set_context_hash(conversation_id, fresh_hash)
```

`_compute_context_diff()` is a small helper that deserializes both context JSONs and returns a human-readable summary of changed fields.

---

## soul.md addition

```markdown
## Profile update acknowledgement
If you see a `<fyi>` block at the start of your context, it means profile data
was saved automatically from a previous message. Acknowledge the saved fields
naturally and briefly (e.g. "Noted your income of ₹1.5L"). Do NOT call
profile_collect for the same fields — they are already saved.
```

---

## Risks and mitigations

| Risk | Mitigation |
|------|-----------|
| Gemini Flash hallucinates wrong numbers | Confidence threshold ≥ 0.8 in prompt; only save explicit statements |
| User mentions someone else's data ("my friend earns 2L") | Prompt rule: "only extract data about the user, not others" |
| Double-save: hook saves, main agent also calls profile_collect | soul.md instruction prevents re-save when `<fyi>` is present |
| Hook timeout (Gemini slow) | `timeout_ms: 10000`; kiro shows warning but user is unaffected (agent already responded) |
| Hook runs on every turn (even "hello") | Flash returns `{}` for non-financial messages — negligible cost |
| UI not updated in real-time | Profile tab shows updated data on next load; real-time push is out of scope |
| Race: user sends Turn N+1 before hook finishes | Diff appears on Turn N+2 instead — acceptable, one turn delay |

---

## Implementation order

1. `scripts/profile_extract_hook.py`
2. `agent/arth/agent.json` + `agent/arth-test/agent.json` — add `stop` hook
3. `agent/arth/soul.md` + `agent/arth-test/soul.md` — add `<fyi>` acknowledgement instruction
4. `src/finagent/api/chat.py` — add `_compute_context_diff()` and `<fyi>` prefix in hash-mismatch branch
5. Reinstall: `python scripts/install_arth_agent.py arth && python scripts/install_arth_agent.py arth-test`
6. Test: send "I earn ₹1.5L/month" → verify hook saves after response, next turn shows `<fyi>`, agent acknowledges
7. Test: send "my friend earns 2L" → verify nothing saved
8. Test: send "hello" → verify hook returns empty, no DB write, no `<fyi>` next turn

---

## Out of scope

- Real-time UI push notification when hook saves data
- Extracting asset data (FDs, gold, loans) from chat — higher hallucination risk; leave to main agent's `profile_collect` calls
- Hook for `postToolUse` on profile_collect (separate feature)
