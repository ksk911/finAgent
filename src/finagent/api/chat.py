"""Chat routes — sync, streaming, history."""
from __future__ import annotations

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
from finagent.api.deps import get_user_id, require_auth, DEMO_USER_ID

log = logging.getLogger("finagent")
router = APIRouter(tags=["chat"])


@router.get("/chat/history")
async def chat_history(request: Request):
    """Return conversation history for the current user."""
    user_id = get_user_id(request)
    if not user_id:
        return JSONResponse({"messages": []})
    conversation_id = get_active_conversation(user_id)
    messages = load_messages(conversation_id, limit=50)
    return JSONResponse({"messages": messages})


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
async def chat_stream(request: Request, user_id: int = Depends(require_auth), query: str = Form(...), conversation_id: int | None = Form(None)):
    """Streaming chat endpoint — returns SSE events as LLM generates tokens."""
    log.info(f"💬 [stream] User query: {query}, conversation_id={conversation_id}")

    return StreamingResponse(
        _acp_stream_generator(user_id, query, conversation_id=conversation_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# ACP-driven chat flow
# ---------------------------------------------------------------------------

# Singleton ACPManager and ConversationRouter — lazily initialized
_acp_manager = None
_conversation_router = None


def _get_acp_manager():
    """Lazily create the singleton ACPManager."""
    global _acp_manager
    if _acp_manager is None:
        from finagent.kiro.acp_manager import ACPManager
        _acp_manager = ACPManager()
    return _acp_manager


def _get_conversation_router():
    """Lazily create the singleton ConversationRouter."""
    global _conversation_router
    if _conversation_router is None:
        from finagent.kiro.conversation import ConversationRouter
        _conversation_router = ConversationRouter(_get_acp_manager())
    return _conversation_router


async def _acp_chat(user_id: int, query: str) -> str:
    """Non-streaming ACP chat — collects all text chunks and returns as string."""
    chunks: list[str] = []
    async for sse_event in _acp_turn(user_id, query):
        # Collect only plain text chunks (not [ACTION...] or [DONE])
        if not sse_event.startswith("["):
            chunks.append(sse_event)
    return "".join(chunks)


async def _acp_stream_generator(user_id: int, query: str, conversation_id: int | None = None):
    """SSE generator for the ACP path — yields data: lines."""
    try:
        async for sse_event in _acp_turn(user_id, query, conversation_id=conversation_id):
            # SSE spec: newlines inside data break the event boundary.
            # Use multi-line data format: each line gets its own "data:" prefix.
            for line in sse_event.split('\n'):
                yield f"data: {line}\n"
            yield "\n"  # empty line = end of event
    except Exception as e:
        log.error(f"ACP stream failed: {e}\n{traceback.format_exc()}")
        yield f"data: [ERROR] {e}\n\n"


async def _acp_turn(user_id: int, query: str, conversation_id: int | None = None):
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
    from finagent.storage.message_ops import save_message, get_active_conversation
    from finagent.tracing import get_tracer

    mgr = _get_acp_manager()
    router = _get_conversation_router()

    # Step 1: Resolve the user's active conversation
    if conversation_id is None:
        conversation_id = get_active_conversation(user_id)

    # --- Tracing: group all spans under one Phoenix session ---
    _using_attributes_ctx = None
    _root_span_ctx = None
    tracer = get_tracer()
    if tracer is not None:
        try:
            from phoenix.otel import using_attributes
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

    try:
        # Step 2: Persist user message (R3.1 — clean text, not wrapped form)
        save_message(conversation_id, "user", query)

        # Step 3: Build per-turn prompt — just the user text.
        # System + context was sent once at session creation (see ConversationRouter).
        # On session-loss recovery, earlier_turns_context is prepended below.
        wrapped_prompt = f"User: {query}"

        # Step 4: Get-or-create ACP session via ConversationRouter (R2.3, R2.4)
        # ensure_started is called internally by the router now
        session_result = await router.get_or_create_session(conversation_id, user_id)

        # If session-loss recovery occurred, emit a notice (R9.2)
        if session_result.recovery_occurred:
            yield "[ACTION_STATUS] Started a fresh session for this conversation."

        # If there's earlier_turns context from recovery, prepend it to the prompt
        if session_result.earlier_turns_context:
            wrapped_prompt = session_result.earlier_turns_context + "\n\n" + wrapped_prompt

        # Context freshness check — if profile/goals/holdings changed since last
        # priming, prepend a fresh context block so the agent sees updated data.
        # KV cache still hits on turns where nothing changed (the majority).
        if not session_result.recovery_occurred:
            import hashlib
            from finagent.storage.conversation_ops import set_context_hash, get_conversation
            fresh_context = prompt_builder.build_context(user_id)
            fresh_hash = hashlib.sha1(fresh_context.encode()).hexdigest()
            conv = get_conversation(conversation_id)
            if conv and conv.context_hash != fresh_hash:
                wrapped_prompt = fresh_context + "\n\n" + wrapped_prompt
                set_context_hash(conversation_id, fresh_hash)

        # Step 5 & 6: Stream ACP events and translate to SSE (R7.1)
        translator = EventTranslator()
        assistant_text_chunks: list[str] = []
        tool_calls: list[dict] = []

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

                # Track tool calls for persistence
                if event.kind == "tool_call":
                    tool_calls.append({
                        "tool_call_id": event.data.get("toolCallId"),
                        "title": event.data.get("title"),
                        "kind": event.data.get("kind"),
                    })

                yield sse_event

            # Step 7: On end_turn, persist assistant message and tool calls (R3.2)
            if event.kind == "end_turn":
                assistant_text = "".join(assistant_text_chunks)
                if assistant_text:
                    save_message(conversation_id, "assistant", assistant_text)

                # Persist tool call records as metadata on a separate message
                if tool_calls:
                    save_message(
                        conversation_id,
                        "tool",
                        f"Called {len(tool_calls)} tool(s)",
                        meta={"tool_calls": tool_calls},
                    )
    finally:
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
        if title:
            yield f"[ACTION_STATUS] {title}..."
        return

    if event.kind == "tool_call":
        title = event.data.get("title")
        status = event.data.get("status")
        if status:
            yield f"[ACTION_STATUS] {status}"
        elif title:
            yield f"[ACTION_STATUS] {title}..."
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

        # Emit status
        if status:
            if status == "completed":
                yield "[ACTION_STATUS] ✅ Done"
            elif status == "running":
                title = event.data.get("title", "Working")
                yield f"[ACTION_STATUS] {title}..."
            else:
                yield f"[ACTION_STATUS] {status}"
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
