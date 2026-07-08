"""EventTranslator — converts ACP session/update events to legacy SSE vocabulary.

Maps typed ACP events (tool_call, tool_call_update, agent_message_chunk,
end_turn) into the browser SSE contract: [ACTION_STATUS], [ACTION:component],
plain text chunks, and [DONE].

Validates: Requirement 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 5.5
"""

from __future__ import annotations

import json
import logging
from typing import Any, AsyncIterator

log = logging.getLogger("finagent.kiro.event_translator")

# Human-friendly status messages shown to users during tool execution.
# Maps tool names (as registered in the MCP server) to short, reassuring phrases.
_TOOL_FRIENDLY_TITLES: dict[str, str] = {
    "mf_search": "Searching mutual funds",
    "mf_analyze": "Analyzing fund performance",
    "portfolio_view": "Looking up your portfolio",
    "goal_manage": "Updating your goals",
    "profile_collect": "Saving your details",
    "think": "Thinking",
    "knowledge_search": "Searching knowledge base",
}

# Patterns that indicate internal ACP events not meant for users
_INTERNAL_PATTERNS = ("Reading SKILL", "Reading ", "SKILL.md")


def _extract_tool_name(raw: str) -> str:
    """Extract a bare tool name from various ACP formats.

    Handles:
    - "Running: @arth-tools/mf_search" → "mf_search"
    - "@arth-tools/mf_search" → "mf_search"
    - "mf_search" → "mf_search"
    """
    # Strip "Running:" prefix
    if raw.startswith("Running:"):
        raw = raw.split(":", 1)[1].strip()
    # Strip @server/ prefix
    if "/" in raw:
        raw = raw.rsplit("/", 1)[1]
    raw = raw.lstrip("@")
    # Strip trailing dots/ellipsis
    raw = raw.rstrip(".")
    return raw


def _is_internal_event(text: str) -> bool:
    """Return True if the status text is an internal ACP event not for users."""
    if not text:
        return False
    return any(p in text for p in _INTERNAL_PATTERNS)


def _contextual_status(tool_name: str, tool_input: dict | str | None) -> str | None:
    """Build a contextual status message using the tool's input arguments.

    Returns a human-friendly string like "Searching for 'large cap direct'" or
    falls back to the generic friendly title if no useful context is available.
    """
    base = _TOOL_FRIENDLY_TITLES.get(tool_name)
    if not base:
        return None

    if not tool_input:
        return base

    # Parse input if it's a JSON string
    if isinstance(tool_input, str):
        try:
            import json
            tool_input = json.loads(tool_input)
        except (json.JSONDecodeError, ValueError):
            return base

    if not isinstance(tool_input, dict):
        return base

    # Extract contextual hint based on tool type
    hint = None
    if tool_name == "mf_search":
        hint = tool_input.get("query")
    elif tool_name == "mf_analyze":
        hint = tool_input.get("scheme_name")
    elif tool_name == "portfolio_view":
        hint = tool_input.get("match")
    elif tool_name == "goal_manage":
        action = tool_input.get("action", "")
        name = tool_input.get("goal_name", "")
        if action and name:
            hint = f"{action} '{name}'"
        elif action:
            hint = action
    elif tool_name == "profile_collect":
        # No useful hint for profile saves
        pass

    if hint and isinstance(hint, str) and len(hint) <= 60:
        return f"{base}: '{hint}'"

    return base


def _friendly_title(raw_title: str | None) -> str | None:
    """Resolve a raw tool title/name to a user-friendly status string.

    Returns None if the event should be suppressed (internal event).
    """
    if not raw_title:
        return None
    # Filter internal events
    if _is_internal_event(raw_title):
        return None
    # Extract tool name from various formats
    tool_name = _extract_tool_name(raw_title)
    # Check if it matches a known tool
    friendly = _TOOL_FRIENDLY_TITLES.get(tool_name)
    if friendly:
        return friendly
    # If the original already looks human-readable (has space, no @, no /), use as-is
    if " " in raw_title and "@" not in raw_title and "/" not in raw_title:
        return raw_title
    # Fallback: title-case the extracted tool name
    return tool_name.replace("_", " ").capitalize()


class EventTranslator:
    """Translates a stream of ACP session/update events into legacy SSE strings.

    Usage::

        translator = EventTranslator()
        async for sse_event in translator.translate(acp_events):
            yield f"data: {sse_event}\\n\\n"

    The translator maintains minimal state to track tool results that carry
    ``ui_component`` and ``ui_data`` fields. These are emitted to the SSE stream
    but stripped from the tool result before it is forwarded to the model context
    (Requirement 5.5).
    """

    def __init__(self) -> None:
        # Track tool results with ui_data so we can strip them from model context
        # Key: toolCallId -> {"ui_component": str, "ui_data": dict}
        self._tool_ui_payloads: dict[str, dict[str, Any]] = {}

    async def translate(self, acp_events: AsyncIterator[dict]) -> AsyncIterator[str]:
        """Translate ACP events into legacy SSE event strings.

        Parameters
        ----------
        acp_events:
            An async iterator yielding parsed JSON-RPC messages from kiro-cli.
            Each message is a dict that may be a notification (``method`` key)
            or a response (``result`` key).

        Yields
        ------
        str
            SSE event strings in the legacy vocabulary:
            - Plain text (from agent_message_chunk)
            - ``[ACTION_STATUS] ...`` (from tool_call / tool_call_update status)
            - ``[ACTION:{component}] {json}`` (from tool results with ui_component)
            - ``[DONE]`` (on end_turn)
        """
        from finagent.tracing import get_tracer

        tracer = get_tracer()
        span = None
        span_cm = None
        if tracer is not None:
            span_cm = tracer.start_as_current_span(
                "chain.event_translator.translate",
                openinference_span_kind="chain",
            )
            span = span_cm.__enter__()

        event_count = 0
        try:
            async for event in acp_events:
                event_count += 1
                async for sse in self._handle_event(event):
                    yield sse
            if span is not None:
                span.set_output(f"events_translated={event_count}")
        except Exception:
            if span is not None:
                span.set_status("ERROR")
            raise
        finally:
            if span_cm is not None:
                span_cm.__exit__(None, None, None)

    async def _handle_event(self, event: dict) -> AsyncIterator[str]:
        """Dispatch a single ACP event to the appropriate handler."""
        # Check if this is the final response with stopReason
        if "result" in event:
            result = event["result"]
            if result.get("stopReason") == "end_turn":
                yield "[DONE]"
            return

        # Notifications have a method and params
        method = event.get("method")
        if method != "session/update":
            return

        params = event.get("params") or {}
        update = params.get("update") or {}
        session_update = update.get("sessionUpdate")

        if session_update == "agent_message_chunk":
            async for sse in self._handle_agent_message_chunk(update):
                yield sse
        elif session_update == "tool_call":
            async for sse in self._handle_tool_call(update):
                yield sse
        elif session_update == "tool_call_chunk":
            # tool_call_chunk is a partial streaming event before tool_call;
            # we can emit a status if a title is available
            async for sse in self._handle_tool_call_chunk(update):
                yield sse
        elif session_update == "tool_call_update":
            async for sse in self._handle_tool_call_update(update):
                yield sse

    async def _handle_agent_message_chunk(self, update: dict) -> AsyncIterator[str]:
        """R7.2: agent_message_chunk → emit text content as plain SSE event."""
        content = update.get("content")
        if content is None:
            return

        # Content can be a dict with type/text or a direct string
        if isinstance(content, dict):
            text = content.get("text", "")
        elif isinstance(content, str):
            text = content
        else:
            return

        if text:
            yield text

    async def _handle_tool_call_chunk(self, update: dict) -> AsyncIterator[str]:
        """Emit [ACTION_STATUS] for tool_call_chunk with a title (streaming start)."""
        title = update.get("title")
        friendly = _friendly_title(title)
        if friendly:
            yield f"[ACTION_STATUS] {friendly}..."

    async def _handle_tool_call(self, update: dict) -> AsyncIterator[str]:
        """R7.4: tool_call with status → emit [ACTION_STATUS].

        For native kiro-cli tools like web_search, the rawOutput with search
        results is included directly on the tool_call event. We extract it here
        to emit a CITATION event to the frontend.
        """
        title = update.get("title")
        status = update.get("status")
        tool_call_id = update.get("toolCallId", "")

        # Emit user-friendly status first
        raw = status or title
        friendly = _friendly_title(raw)
        if friendly:
            yield f"[ACTION_STATUS] {friendly}..."



    async def _handle_tool_call_update(self, update: dict) -> AsyncIterator[str]:
        """R7.3, R7.4: tool_call_update → emit [ACTION:component] or [ACTION_STATUS].

        When a tool_call_update has status "completed" and rawOutput contains
        ui_component + ui_data, emit the UI action event. Otherwise emit a
        status message.
        """
        tool_call_id = update.get("toolCallId", "")
        status = update.get("status")
        raw_output = update.get("rawOutput")

        # Parse rawOutput if it's a JSON string
        output = self._parse_raw_output(raw_output)

        if output and isinstance(output, dict):
            ui_component = output.get("ui_component")
            ui_data = output.get("ui_data")


            if ui_component and ui_data:
                # R7.3: Emit [ACTION:{component}] {json(ui_data)}
                yield f"[ACTION:{ui_component}] {json.dumps(ui_data)}"

                # Track for stripping from model context (R5.5)
                # But don't strip native web_search results because the model needs them!
                if "items" not in output:
                    self._tool_ui_payloads[tool_call_id] = {
                        "ui_component": ui_component,
                        "ui_data": ui_data,
                    }
                return

        # R7.4: Emit status message if present
        if status:
            if status == "completed":
                # Don't emit "Done" as a separate step — the next tool or text
                # arriving naturally signals completion to the user.
                pass
            elif status == "running":
                title = update.get("title")
                friendly = _friendly_title(title)
                if friendly:
                    yield f"[ACTION_STATUS] {friendly}..."
            else:
                friendly = _friendly_title(status)
                if friendly:
                    yield f"[ACTION_STATUS] {friendly}..."

    def _parse_raw_output(self, raw_output: Any) -> Any:
        """Parse rawOutput from a tool_call_update event.

        rawOutput may be a JSON string, a dict, or None.
        Handles the kiro-cli envelope format:
        {"items": [{"Json": {"content": [{"type": "text", "text": "..."}], "isError": false}}]}
        """
        if raw_output is None:
            return None
        if isinstance(raw_output, dict):
            parsed = raw_output
        elif isinstance(raw_output, str):
            try:
                parsed = json.loads(raw_output)
            except (json.JSONDecodeError, ValueError):
                return None
        else:
            return None

        # Unwrap kiro-cli envelope: items[0].Json.content[0].text
        if isinstance(parsed, dict) and "items" in parsed and not parsed.get("ui_component"):
            items = parsed.get("items")
            if isinstance(items, list) and items:
                first_item = items[0]
                if isinstance(first_item, dict):
                    json_block = first_item.get("Json")
                    if isinstance(json_block, dict):
                        content = json_block.get("content")
                        if isinstance(content, list) and content:
                            first_content = content[0]
                            if isinstance(first_content, dict) and first_content.get("type") == "text":
                                text = first_content.get("text", "")
                                try:
                                    return json.loads(text)
                                except (json.JSONDecodeError, ValueError):
                                    pass

        return parsed

    def strip_ui_data_from_tool_result(self, tool_call_id: str, result: dict) -> dict:
        """Strip ui_data from a tool result before forwarding to model context.

        Per Requirement 5.5, ui_data is emitted to the SSE stream but must NOT
        be included in subsequent prompt context sent to the model.

        Parameters
        ----------
        tool_call_id:
            The tool call identifier.
        result:
            The full tool result dict.

        Returns
        -------
        dict
            A copy of the result with ui_data and ui_component removed,
            containing only agent_summary and other model-safe fields.
        """
        if not isinstance(result, dict):
            return result

        # Return a copy without ui_data and ui_component
        stripped = {k: v for k, v in result.items() if k not in ("ui_data", "ui_component")}
        return stripped

    def get_ui_payload(self, tool_call_id: str) -> dict[str, Any] | None:
        """Retrieve the stored UI payload for a tool call, if any."""
        return self._tool_ui_payloads.get(tool_call_id)

    def clear(self) -> None:
        """Reset translator state between turns if needed."""
        self._tool_ui_payloads.clear()
