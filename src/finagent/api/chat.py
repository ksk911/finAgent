"""Chat routes — sync, streaming, history."""
from __future__ import annotations

import json
import logging
import re
import traceback
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from finagent.kiro.acp_manager import ACPEvent
    from finagent.kiro.event_translator import EventTranslator

_ANSI_RE = re.compile(r'\x1b\[[0-9;]*[a-zA-Z]|\[(?:[0-9;]+)m')

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, StreamingResponse

from finagent.storage.message_ops import load_messages, get_active_conversation
from finagent.storage.conversation_ops import get_conversation
from finagent.api.deps import get_user_id, require_auth, DEMO_USER_ID

log = logging.getLogger("finagent")
router = APIRouter(tags=["chat"])


@router.get("/chat/history")
async def chat_history(request: Request):
    """Return conversation history for the current user."""
    user_id = get_user_id(request)
    log.info(f"📜 [history] user_id={user_id}, cookies={list(request.cookies.keys())}")
    if not user_id:
        return JSONResponse({"messages": []})
    conversation_id = get_active_conversation(user_id)
    messages = load_messages(conversation_id, limit=50)
    log.info(f"📜 [history] conv_id={conversation_id}, message_count={len(messages)}")
    return JSONResponse({"messages": messages, "conversation_id": conversation_id})


@router.get("/chat/history/{conversation_id}")
async def chat_history_by_id(conversation_id: int, user_id: int = Depends(require_auth)):
    """Return messages for a specific conversation owned by the user."""
    conv = get_conversation(conversation_id)
    if not conv or conv.user_id != user_id:
        return JSONResponse({"messages": []}, status_code=404)
    messages = load_messages(conversation_id, limit=50)
    return JSONResponse({"messages": messages, "conversation_id": conversation_id})


@router.post("/chat")
async def chat(request: Request, query: str = Form(...)):
    """Chat endpoint — classify intent and route to agent via ACP."""
    user_id = get_user_id(request) or DEMO_USER_ID
    log.info(f"💬 User query: {query}")

    try:
        response = await _acp_chat(user_id, query)
        return JSONResponse({"status": "ok", "response": response})
    except Exception as e:
        log.error(f"ACP chat failed: {e}\n{traceback.format_exc()}")
        return JSONResponse({"status": "error", "message": str(e)}, status_code=500)


@router.post("/chat/stream")
async def chat_stream(
    request: Request,
    user_id: int = Depends(require_auth),
    query: str = Form(...),
    conversation_id: int | None = Form(None),
    agent: str | None = Form(None),
):
    """Streaming chat endpoint — returns SSE events as LLM generates tokens.

    `agent` selects which agent answers (e.g. the Tax tab passes "arth-tax");
    defaults to the dashboard agent. Validated against the allowlist.
    """
    log.info(f"💬 [stream] query={query!r}, conversation_id={conversation_id}, agent={agent!r}")

    return StreamingResponse(
        _acp_stream_generator(user_id, query, conversation_id=conversation_id, agent=agent),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# ACP-driven chat flow
# ---------------------------------------------------------------------------

import os

# Per-agent ACPManager + ConversationRouter registries (one kiro subprocess per
# agent). Dashboard chat uses the default agent; the Tax tab passes
# agent="arth-tax" so it routes to the tax specialist. agent ⊆ allowlist.
_VALID_AGENTS = ("arth", "arth-test", "arth-tax", "arth-tax-v2")
_DEFAULT_AGENT = os.environ.get("ARTH_AGENT_NAME", "arth")

_acp_managers: dict = {}
_conversation_routers: dict = {}


def _resolve_agent(agent: str | None) -> str:
    """Validate the requested agent against the allowlist; fall back to default."""
    name = (agent or _DEFAULT_AGENT).strip()
    if name not in _VALID_AGENTS:
        log.warning("Unknown agent %r requested; using default %r", name, _DEFAULT_AGENT)
        return _DEFAULT_AGENT
    return name


def _get_acp_manager(agent: str | None = None):
    """Lazily create (and cache) the ACPManager for the resolved agent."""
    name = _resolve_agent(agent)
    if name not in _acp_managers:
        from finagent.kiro.acp_manager import ACPManager
        _acp_managers[name] = ACPManager(agent_name=name)
    return _acp_managers[name]


def _get_conversation_router(agent: str | None = None):
    """Lazily create (and cache) the ConversationRouter for the resolved agent."""
    name = _resolve_agent(agent)
    if name not in _conversation_routers:
        from finagent.kiro.conversation import ConversationRouter
        _conversation_routers[name] = ConversationRouter(_get_acp_manager(name))
    return _conversation_routers[name]


async def _acp_chat(user_id: int, query: str) -> str:
    """Non-streaming ACP chat — collects all text chunks and returns as string."""
    chunks: list[str] = []
    async for sse_event in _acp_turn(user_id, query):
        # Collect only plain text chunks (not [ACTION...] or [DONE])
        if not sse_event.startswith("["):
            chunks.append(sse_event)
    return "".join(chunks)


async def _acp_stream_generator(user_id: int, query: str, conversation_id: int | None = None, agent: str | None = None):
    """SSE generator for the ACP path — yields data: lines."""
    try:
        async for sse_event in _acp_turn(user_id, query, conversation_id=conversation_id, agent=agent):
            # SSE spec: newlines inside data break the event boundary.
            # Use multi-line data format: each line gets its own "data:" prefix.
            for line in sse_event.split('\n'):
                yield f"data: {line}\n"
            yield "\n"  # empty line = end of event
    except Exception as e:
        log.error(f"ACP stream failed: {e}\n{traceback.format_exc()}")
        yield f"data: [ERROR] {e}\n\n"


async def _acp_turn(user_id: int, query: str, conversation_id: int | None = None, agent: str | None = None):
    """Execute a full ACP turn: persist → prompt → translate → persist.

    Yields SSE event strings (text chunks, [ACTION_STATUS], [ACTION:...], [DONE]).

    Steps:
    1. Resolve or create the user's active conversation.
    2. Persist the user message to the messages table (R3.1).
    3. Build the wrapped prompt via PromptBuilder (R4.1).
    4. Get-or-create ACP session via ConversationRouter (R2.3, R2.4).
    5. Stream events via ACPManager.prompt().
    6. Translate ACP events to SSE via EventTranslator (R7.1).
    7. On end_turn, persist assistant message and tool calls (R3.2).
    """
    from finagent.kiro.acp_manager import ACPEvent
    from finagent.kiro.event_translator import EventTranslator
    from finagent.kiro import prompt_builder
    from finagent.storage.message_ops import save_message, update_message, get_active_conversation
    from finagent.tracing import get_tracer

    mgr = _get_acp_manager(agent)
    router = _get_conversation_router(agent)

    # Step 1: Resolve the user's active conversation
    if conversation_id is None:
        conversation_id = get_active_conversation(user_id)

    # --- Tracing: group all spans under one Phoenix session ---
    _using_attributes_ctx = None
    _root_span_ctx = None
    tracer = get_tracer()
    if tracer is not None:
        try:
            from phoenix.otel import using_attributes  # type: ignore
            _using_attributes_ctx = using_attributes(
                session_id=str(conversation_id),
                user_id=str(user_id),
            )
            _using_attributes_ctx.__enter__()
        except ImportError:
            _using_attributes_ctx = None

        # Create a root span for the entire turn so child spans nest under it
        _root_span_ctx = tracer.start_as_current_span(
            "acp.turn",
            openinference_span_kind="chain",
        )
        _root_span = _root_span_ctx.__enter__()
        _root_span.set_attributes({
            "user.id": str(user_id),
            "conversation.id": conversation_id,
        })
        _root_span.set_input(query)

    # Incremental-save bookkeeping
    import time as _time
    _assistant_msg_id: int | None = None   # DB primary key of the pre-created row
    _chunk_count = 0                        # chunks since last flush
    _last_flush_ts = _time.monotonic()      # timestamp of last DB write
    _FLUSH_INTERVAL_S = 1.0                 # min seconds between flushes
    _FLUSH_CHUNK_COUNT = 20                 # min chunks between flushes

    def _build_meta(thinking_steps, actions, timeline):
        """Build the metadata dict from accumulated state."""
        meta: dict | None = None
        if thinking_steps or actions or timeline:
            meta = {}
            if thinking_steps:
                meta["thinking_steps"] = thinking_steps
            if actions:
                meta["actions"] = actions
            if timeline:
                meta["timeline"] = timeline
        return meta

    def _flush_to_db(assistant_text_chunks, thinking_steps, actions, timeline, force=False):
        """Flush accumulated text + metadata to the pre-created DB row.

        Throttled to avoid hammering SQLite on every token. Pass force=True
        for state-change events (tool calls, actions) or at end_turn.
        """
        nonlocal _chunk_count, _last_flush_ts, _assistant_msg_id
        if _assistant_msg_id is None:
            return
        now = _time.monotonic()
        if not force and _chunk_count < _FLUSH_CHUNK_COUNT and (now - _last_flush_ts) < _FLUSH_INTERVAL_S:
            return
        text = "".join(assistant_text_chunks)
        if not text:
            return
        try:
            update_message(_assistant_msg_id, text, meta=_build_meta(thinking_steps, actions, timeline))
        except Exception:
            log.debug("Incremental flush failed (will retry)", exc_info=True)
        _chunk_count = 0
        _last_flush_ts = now

    try:
        # Step 2: Persist user message (R3.1 — clean text, not wrapped form)
        save_message(conversation_id, "user", query)

        # Step 3: Build wrapped prompt — identity context + user text (R4.1, R4.2)
        wrapped_prompt = prompt_builder.build(user_id, conversation_id, query)

        # Step 4: Get-or-create ACP session via ConversationRouter (R2.3, R2.4)
        # ensure_started is called internally by the router now
        session_result = await router.get_or_create_session(conversation_id, user_id)

        # If session-loss recovery occurred, emit a notice (R9.2)
        if session_result.recovery_occurred:
            yield "[ACTION_STATUS] Started a fresh session for this conversation."

        # If there's earlier_turns context from recovery, prepend it to the prompt
        if session_result.earlier_turns_context:
            wrapped_prompt = session_result.earlier_turns_context + "\n\n" + wrapped_prompt

        # Pre-create an empty assistant message row so incremental flushes have a target
        _assistant_msg_id = save_message(conversation_id, "assistant", "")

        # Step 5 & 6: Stream ACP events and translate to SSE (R7.1)
        translator = EventTranslator()
        assistant_text_chunks: list[str] = []
        tool_calls: list[dict] = []
        thinking_steps: list[str] = []
        actions: list[dict] = []
        # Timeline preserves the sequential order of text segments, tool calls, and actions
        timeline: list[dict] = []
        # Track current text segment index for grouping consecutive text chunks
        _current_text_idx: int | None = None

        async for event in mgr.prompt(session_result.session_id, wrapped_prompt):
            # Translate the event to SSE strings
            async for sse_event in _translate_acp_event(translator, event):
                # Track assistant text for persistence
                if event.kind == "agent_message_chunk":
                    content = event.data.get("content")
                    if isinstance(content, dict):
                        text = content.get("text", "")
                    elif isinstance(content, str):
                        text = content
                    else:
                        text = ""
                    if text:
                        assistant_text_chunks.append(text)
                        _chunk_count += 1
                        # Append to current text segment or start a new one
                        if _current_text_idx is not None and timeline[_current_text_idx]["kind"] == "text":
                            timeline[_current_text_idx]["content"] += text
                        else:
                            _current_text_idx = len(timeline)
                            timeline.append({"kind": "text", "content": text})
                        # Throttled incremental flush
                        _flush_to_db(assistant_text_chunks, thinking_steps, actions, timeline)

                # Track tool calls for persistence
                if event.kind == "tool_call":
                    tool_calls.append({
                        "tool_call_id": event.data.get("toolCallId"),
                        "title": event.data.get("title"),
                        "kind": event.data.get("kind"),
                    })

                # Track thinking steps (ACTION_STATUS) for persistence
                if sse_event.startswith("[ACTION_STATUS] "):
                    step_text = sse_event[16:]
                    # Don't store the trailing "..." or "✅ Done" as separate steps
                    if step_text.endswith("..."):
                        step_text = step_text[:-3]
                    if step_text and step_text != "✅ Done":
                        # Deduplicate consecutive identical steps
                        if not thinking_steps or thinking_steps[-1] != step_text:
                            thinking_steps.append(step_text)
                            timeline.append({"kind": "tool_status", "label": step_text})
                            _current_text_idx = None  # Next text starts a new segment
                            # Force flush on state change so thinking steps survive
                            _flush_to_db(assistant_text_chunks, thinking_steps, actions, timeline, force=True)

                # Track UI actions for persistence
                if sse_event.startswith("[ACTION:"):
                    m = re.match(r'^\[ACTION:(\w+)\]\s*(.+)$', sse_event, re.DOTALL)
                    if m:
                        try:
                            action_data = {"type": m.group(1), "data": json.loads(m.group(2))}
                            actions.append(action_data)
                            timeline.append({"kind": "action", "type": m.group(1), "data": action_data["data"]})
                            _current_text_idx = None  # Next text starts a new segment
                            # Force flush on action so citations etc. survive
                            _flush_to_db(assistant_text_chunks, thinking_steps, actions, timeline, force=True)
                        except (json.JSONDecodeError, ValueError):
                            pass

                yield sse_event

            # Step 7: On end_turn, do a final flush and persist tool calls (R3.2)
            if event.kind == "end_turn":
                _flush_to_db(assistant_text_chunks, thinking_steps, actions, timeline, force=True)

                # Persist tool call records as metadata on a separate message
                if tool_calls:
                    save_message(
                        conversation_id,
                        "tool",
                        f"Called {len(tool_calls)} tool(s)",
                        meta={"tool_calls": tool_calls},
                    )
    finally:
        # Final safety flush — catches disconnects, cancellations, server kills
        try:
            _flush_to_db(assistant_text_chunks, thinking_steps, actions, timeline, force=True)
            if tool_calls:
                save_message(
                    conversation_id,
                    "tool",
                    f"Called {len(tool_calls)} tool(s)",
                    meta={"tool_calls": tool_calls},
                )
        except Exception:
            log.debug("Final flush in finally failed", exc_info=True)

        # Exit the root trace span
        if _root_span_ctx is not None:
            _root_span_ctx.__exit__(None, None, None)
        # Exit the using_attributes context manager
        if _using_attributes_ctx is not None:
            _using_attributes_ctx.__exit__(None, None, None)


async def _translate_acp_event(translator: EventTranslator, event: ACPEvent):
    """Translate a single ACPEvent into SSE strings using the EventTranslator.

    The EventTranslator expects raw JSON-RPC messages, but we have typed
    ACPEvent objects from ACPManager. We adapt the interface here.
    """
    from finagent.kiro.acp_manager import ACPEvent
    from finagent.kiro.event_translator import _friendly_title

    if event.kind == "end_turn":
        yield "[DONE]"
        return

    if event.kind == "agent_message_chunk":
        content = event.data.get("content")
        if isinstance(content, dict):
            text = content.get("text", "")
        elif isinstance(content, str):
            text = content
        else:
            text = ""
        if text:
            yield text
        return

    if event.kind == "tool_call_chunk":
        title = event.data.get("title")
        friendly = _friendly_title(title)
        if friendly:
            yield f"[ACTION_STATUS] {friendly}..."
        return

    if event.kind == "tool_call":
        title = event.data.get("title")
        status = event.data.get("status")
        # Extract tool input for contextual status
        tool_input = (
            event.data.get("rawInput")
            or event.data.get("input")
            or event.data.get("arguments")
            or event.data.get("params")
        )
        # Resolve tool name from status or title
        raw = status or title
        if not raw:
            return
        from finagent.kiro.event_translator import _extract_tool_name, _is_internal_event, _contextual_status
        if _is_internal_event(raw):
            return
        tool_name = _extract_tool_name(raw)
        # Try contextual status with input args, fall back to generic friendly
        contextual = _contextual_status(tool_name, tool_input)
        if contextual:
            yield f"[ACTION_STATUS] {contextual}..."
        else:
            friendly = _friendly_title(raw)
            if friendly:
                yield f"[ACTION_STATUS] {friendly}..."
        return

    if event.kind == "tool_call_update":
        import json as _json

        tool_call_id = event.data.get("toolCallId", "")
        status = event.data.get("status")
        raw_output = event.data.get("rawOutput")

        # Parse rawOutput
        output = translator._parse_raw_output(raw_output)

        if output and isinstance(output, dict):
            ui_component = output.get("ui_component")
            ui_data = output.get("ui_data")
            if ui_component and ui_data:
                yield f"[ACTION:{ui_component}] {_json.dumps(ui_data)}"
                return

            # Native kiro-cli web_search: {"items": [{"Json": {"results": [{"url":..., "title":..., "domain":...}]}}]}
            # kiro-cli enforces this JSON structure at the ACP contract level — we just read it.
            if not ui_component and "items" in output:
                items = output.get("items")
                if isinstance(items, list) and items:
                    first_item = items[0]
                    if isinstance(first_item, dict):
                        json_block = first_item.get("Json")
                        if isinstance(json_block, dict) and "results" in json_block:
                            results = json_block.get("results")
                            if isinstance(results, list) and results:
                                web_ui_data = [
                                    {
                                        "url": r.get("url"),
                                        "source": r.get("domain") or r.get("title") or r.get("url"),
                                    }
                                    for r in results
                                    if isinstance(r, dict) and r.get("url")
                                ]
                                if web_ui_data:
                                    yield f"[ACTION:CITATION] {_json.dumps(web_ui_data)}"
                                    return

        # Emit status (skip "completed" — it's noise between steps)
        if status:
            if status == "completed":
                pass  # Silent — next step or text signals completion
            elif status == "running":
                title = event.data.get("title")
                friendly = _friendly_title(title)
                if friendly:
                    yield f"[ACTION_STATUS] {friendly}..."
            else:
                friendly = _friendly_title(status)
                if friendly:
                    yield f"[ACTION_STATUS] {friendly}..."
        return

    if event.kind == "metadata":
        # Log metering info (R15.1) but don't emit to SSE
        metering = event.data.get("meteringUsage")
        duration = event.data.get("turnDurationMs")
        if metering or duration:
            log.info(
                "ACP turn metrics: metering=%s duration_ms=%s",
                metering,
                duration,
            )
        return
