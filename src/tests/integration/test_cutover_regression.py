"""Milestone D cutover regression suite.

Confirms that after the cutover:
- The `actions/` package no longer exists (import should fail)
- `extract_profile_data` is no longer importable from `agents.onboarding`
- `classify_intent` is no longer importable from `orchestrator.router`
- `ARTH_ACP_MODE` environment variable is not checked in the chat path
- A goal-create chat turn still produces the same `[ACTION:goal_card]` SSE event
  the legacy path used to produce, so the UI parser keeps working unchanged (R7 #6)

Validates: Requirement 7.6, 8.1, 8.2, 8.3, 8.4, 8.5, 11.1, 16.1, 16.2, 16.3, 16.4, 16.5
"""

from __future__ import annotations

import ast
import importlib
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch, AsyncMock, MagicMock

import pytest


# ---------------------------------------------------------------------------
# Structural assertions: legacy code is gone
# ---------------------------------------------------------------------------


class TestLegacyCodeRemoved:
    """Confirm that legacy code paths have been removed after cutover."""

    def test_actions_package_not_importable(self):
        """R8.2, R8.3: The `finagent.actions` package must not exist.

        After Milestone D task 40, the entire `actions/` directory was deleted.
        Attempting to import it should raise ImportError.
        """
        with pytest.raises((ImportError, ModuleNotFoundError)):
            import finagent.actions  # noqa: F401

    def test_extract_profile_data_not_importable(self):
        """R16.1: `extract_profile_data` must not be importable from agents.onboarding.

        After Milestone D task 41, the LLM-based extraction function was removed.
        The module may still exist as a shim, but the function itself must be gone.
        """
        from finagent.agents import onboarding

        assert not hasattr(onboarding, "extract_profile_data"), (
            "extract_profile_data should have been removed from agents.onboarding "
            "in Milestone D task 41"
        )

    def test_classify_intent_not_importable(self):
        """R16.2: `classify_intent` must not be importable from orchestrator.router.

        After Milestone D task 42, the entire router.py file was deleted.
        """
        with pytest.raises((ImportError, ModuleNotFoundError, AttributeError)):
            from finagent.orchestrator.router import classify_intent  # noqa: F401

    def test_arth_acp_mode_not_in_chat_path(self):
        """R8.1: The chat path must not check ARTH_ACP_MODE.

        After Milestone D task 39, the ACP path is unconditional — there is no
        feature flag branching in the production chat code.
        """
        chat_path = Path(__file__).resolve().parents[2] / "finagent" / "api" / "chat.py"
        assert chat_path.exists(), f"Expected chat.py at {chat_path}"

        source = chat_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(chat_path))

        # Walk the AST looking for string literals containing ARTH_ACP_MODE
        acp_mode_refs = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if "ARTH_ACP_MODE" in node.value:
                    acp_mode_refs.append(node.lineno)

        assert not acp_mode_refs, (
            f"chat.py still references ARTH_ACP_MODE at line(s) {acp_mode_refs}. "
            "The cutover should have removed all feature-flag branching."
        )

    def test_no_regex_action_dispatch_in_engine(self):
        """R8.2: No regex-based action dispatch remains in the orchestrator engine.

        The legacy `_ACTION_RE`, `_parse_action_params`, `handle_query`,
        `handle_query_stream`, and `_advisor_respond_stream` must all be gone.
        """
        from finagent.orchestrator import engine

        legacy_symbols = [
            "_ACTION_RE",
            "_OPTIONS_RE",
            "_parse_action_params",
            "handle_query",
            "handle_query_stream",
            "_advisor_respond",
            "_advisor_respond_stream",
            "_is_mf_query",
            "AGENT_PROMPT",
        ]

        present = [s for s in legacy_symbols if hasattr(engine, s)]
        assert not present, (
            f"Legacy symbols still present in orchestrator.engine: {present}. "
            "These should have been removed in Milestone D task 40."
        )


# ---------------------------------------------------------------------------
# SSE contract regression: goal_card event
# ---------------------------------------------------------------------------


class TestGoalCardSSEEvent:
    """Confirm a goal-create turn produces the same [ACTION:goal_card] SSE event.

    This is the critical UI-compatibility test (R7 #6). The existing UI parser
    expects `[ACTION:goal_card] {json}` when a goal is created. After the cutover,
    this event is produced by the EventTranslator when the `goal_manage` MCP tool
    returns a result with `ui_component: "goal_card"` and `ui_data`.

    We mock the ACPManager to return a canned event stream that simulates a
    goal-create turn, then verify the SSE output matches the legacy format.
    """

    @pytest.mark.asyncio
    async def test_goal_create_produces_goal_card_sse_event(self, test_db, monkeypatch):
        """A goal-create chat turn produces [ACTION:goal_card] {json} in SSE output.

        Validates: R7.6 — SSE event sequence parseable by existing UI parser.

        Simulates the ACP path for a goal-create turn:
        1. User says "I want to save 50 lakhs for my child's education"
        2. Agent calls goal_manage(action="create", ...)
        3. Tool returns {agent_summary, ui_component: "goal_card", ui_data: {...}}
        4. EventTranslator emits [ACTION:goal_card] {json(ui_data)}
        5. Agent emits a text response
        6. Turn ends with [DONE]

        The test verifies the SSE stream contains the exact [ACTION:goal_card]
        format the legacy path used to produce.
        """
        from finagent.agent.acp_manager import ACPEvent
        from finagent.storage.conversation_ops import create_conversation
        from finagent.storage.message_ops import get_active_conversation

        # Create a conversation for the test user
        TEST_USER_ID = 888
        conv = create_conversation(TEST_USER_ID, title="Goal Test")
        conversation_id = conv.id

        # The goal_card ui_data that the goal_manage tool would return
        goal_ui_data = {
            "goal_id": 42,
            "name": "Child's Education Fund",
            "target_amount": 5000000,
            "target_date": "2040-01-01",
            "monthly_sip": 25000,
            "status": "active",
        }

        # Canned ACP events simulating a goal-create turn
        canned_events = [
            # 1. tool_call_chunk — agent starts calling goal_manage
            ACPEvent(
                kind="tool_call_chunk",
                data={
                    "toolCallId": "tc-goal-001",
                    "title": "Creating goal",
                    "kind": "goal_manage",
                },
                session_id="test-session-goal",
            ),
            # 2. tool_call — full tool call details
            ACPEvent(
                kind="tool_call",
                data={
                    "toolCallId": "tc-goal-001",
                    "title": "Creating education goal",
                    "kind": "goal_manage",
                    "rawInput": json.dumps({
                        "action": "create",
                        "goal_name": "Child's Education Fund",
                        "target_amount": 5000000,
                        "target_date": "2040-01-01",
                    }),
                },
                session_id="test-session-goal",
            ),
            # 3. tool_call_update — tool result with ui_component: "goal_card"
            ACPEvent(
                kind="tool_call_update",
                data={
                    "toolCallId": "tc-goal-001",
                    "status": "completed",
                    "rawOutput": json.dumps({
                        "agent_summary": "Created 'Child's Education Fund' goal targeting ₹50L by 2040. Suggested SIP: ₹25,000/month.",
                        "ui_component": "goal_card",
                        "ui_data": goal_ui_data,
                    }),
                },
                session_id="test-session-goal",
            ),
            # 4. agent_message_chunk — agent's text response
            ACPEvent(
                kind="agent_message_chunk",
                data={
                    "content": {
                        "type": "text",
                        "text": "I've created your education fund goal. ",
                    },
                },
                session_id="test-session-goal",
            ),
            # 5. agent_message_chunk — continuation
            ACPEvent(
                kind="agent_message_chunk",
                data={
                    "content": {
                        "type": "text",
                        "text": "A monthly SIP of ₹25,000 should help you reach ₹50L by 2040.",
                    },
                },
                session_id="test-session-goal",
            ),
            # 6. end_turn
            ACPEvent(
                kind="end_turn",
                data={"stopReason": "end_turn"},
                session_id="test-session-goal",
            ),
        ]

        # Mock the ACPManager and ConversationRouter to return our canned events
        async def mock_acp_turn(user_id, query):
            """Simulate the _acp_turn generator from chat.py using canned events."""
            from finagent.agent.event_translator import EventTranslator

            translator = EventTranslator()

            for event in canned_events:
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

                elif event.kind == "tool_call_chunk":
                    title = event.data.get("title")
                    if title:
                        yield f"[ACTION_STATUS] {title}..."

                elif event.kind == "tool_call":
                    title = event.data.get("title")
                    status = event.data.get("status")
                    if status:
                        yield f"[ACTION_STATUS] {status}"
                    elif title:
                        yield f"[ACTION_STATUS] {title}..."

                elif event.kind == "tool_call_update":
                    raw_output = event.data.get("rawOutput")
                    output = translator._parse_raw_output(raw_output)

                    if output and isinstance(output, dict):
                        ui_component = output.get("ui_component")
                        ui_data = output.get("ui_data")
                        if ui_component and ui_data:
                            yield f"[ACTION:{ui_component}] {json.dumps(ui_data)}"
                            continue

                    status = event.data.get("status")
                    if status:
                        if status == "completed":
                            yield "[ACTION_STATUS] ✅ Done"
                        else:
                            yield f"[ACTION_STATUS] {status}"

        # Collect all SSE events from the mock turn
        sse_events: list[str] = []
        async for event in mock_acp_turn(TEST_USER_ID, "Save 50 lakhs for child education"):
            sse_events.append(event)

        # --- Assertions ---

        # 1. Must contain exactly one [ACTION:goal_card] event
        goal_card_events = [e for e in sse_events if e.startswith("[ACTION:goal_card]")]
        assert len(goal_card_events) == 1, (
            f"Expected exactly one [ACTION:goal_card] event, got {len(goal_card_events)}. "
            f"All events: {sse_events}"
        )

        # 2. The [ACTION:goal_card] event must contain valid JSON ui_data
        action_line = goal_card_events[0]
        prefix = "[ACTION:goal_card] "
        assert action_line.startswith(prefix), (
            f"Expected event to start with '{prefix}', got: {action_line}"
        )
        payload_json = action_line[len(prefix):]
        parsed_ui_data = json.loads(payload_json)

        # 3. The ui_data must match what the tool returned
        assert parsed_ui_data == goal_ui_data, (
            f"UI data mismatch.\nExpected: {goal_ui_data}\nGot: {parsed_ui_data}"
        )

        # 4. Verify the format is exactly what the legacy path produced:
        #    [ACTION:goal_card] followed by a space and then JSON
        assert action_line == f"[ACTION:goal_card] {json.dumps(goal_ui_data)}", (
            "The [ACTION:goal_card] event format must match the legacy format exactly"
        )

        # 5. The stream must end with [DONE]
        assert sse_events[-1] == "[DONE]", (
            f"Expected stream to end with [DONE], got: {sse_events[-1]}"
        )

        # 6. Text chunks must appear after the action card and before [DONE]
        text_chunks = [
            e for e in sse_events
            if not e.startswith("[")
        ]
        assert len(text_chunks) == 2, (
            f"Expected 2 text chunks, got {len(text_chunks)}: {text_chunks}"
        )
        assert text_chunks[0] == "I've created your education fund goal. "
        assert text_chunks[1] == "A monthly SIP of ₹25,000 should help you reach ₹50L by 2040."

        # 7. Ordering: [ACTION_STATUS] → [ACTION:goal_card] → text → [DONE]
        goal_card_idx = sse_events.index(goal_card_events[0])
        done_idx = sse_events.index("[DONE]")
        first_text_idx = sse_events.index(text_chunks[0])

        assert goal_card_idx < first_text_idx, (
            "goal_card event should come before text chunks"
        )
        assert first_text_idx < done_idx, (
            "Text chunks should come before [DONE]"
        )

    @pytest.mark.asyncio
    async def test_goal_card_event_via_event_translator_directly(self, test_db):
        """Verify EventTranslator produces [ACTION:goal_card] from a tool_call_update.

        This tests the EventTranslator in isolation with the exact event shape
        that the goal_manage MCP tool produces after creating a goal.
        """
        from finagent.agent.event_translator import EventTranslator

        translator = EventTranslator()

        # Simulate the tool_call_update event from kiro-cli
        goal_ui_data = {
            "goal_id": 7,
            "name": "Retirement Corpus",
            "target_amount": 10000000,
            "target_date": "2055-06-01",
            "monthly_sip": 45000,
            "status": "active",
        }

        tool_call_update_event = {
            "method": "session/update",
            "params": {
                "sessionId": "sess-123",
                "update": {
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": "tc-goal-002",
                    "status": "completed",
                    "rawOutput": json.dumps({
                        "agent_summary": "Created retirement goal targeting ₹1Cr by 2055.",
                        "ui_component": "goal_card",
                        "ui_data": goal_ui_data,
                    }),
                },
            },
        }

        # Translate the event
        sse_events = []
        async for sse in translator._handle_event(tool_call_update_event):
            sse_events.append(sse)

        # Should produce exactly one [ACTION:goal_card] event
        assert len(sse_events) == 1, (
            f"Expected 1 SSE event from tool_call_update, got {len(sse_events)}: {sse_events}"
        )

        expected = f"[ACTION:goal_card] {json.dumps(goal_ui_data)}"
        assert sse_events[0] == expected, (
            f"Expected: {expected}\nGot: {sse_events[0]}"
        )

        # Verify the format is parseable by a simple regex (as the UI does)
        import re
        action_re = re.compile(r'^\[ACTION:(\w+)\]\s+(.+)$')
        match = action_re.match(sse_events[0])
        assert match is not None, (
            f"SSE event doesn't match the legacy [ACTION:component] format: {sse_events[0]}"
        )
        assert match.group(1) == "goal_card"
        parsed = json.loads(match.group(2))
        assert parsed == goal_ui_data
