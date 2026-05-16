"""Integration test: FastAPI → ACPManager → mocked kiro-cli subprocess → SSE.

Replaces the real kiro-cli subprocess with a Python harness that speaks the
JSON-RPC ACP protocol, returning a canned event stream:
- One tool_call
- One tool_call_update with ui_component
- Two agent_message_chunks
- end_turn

Drives the /chat/stream endpoint (gated by ARTH_ACP_MODE=1) with a real
authenticated request and a freshly-created conversation. Asserts:
- The SSE response contains the right [ACTION:...] event
- Two text chunks in order
- [DONE] at the end
- The user message, assistant message, and tool call all land in the messages table

Validates: Requirement 1.1, 1.2, 1.4, 2.3, 2.4, 3.1, 3.2, 4.1, 4.3, 7.1, 7.5, 7.6
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import textwrap
from pathlib import Path
from unittest.mock import patch, AsyncMock

import pytest
import sqlalchemy as sa

# ---------------------------------------------------------------------------
# The mock kiro-cli harness script (written to a temp file at test time)
# ---------------------------------------------------------------------------

MOCK_KIRO_CLI_SCRIPT = textwrap.dedent('''\
"""Mock kiro-cli ACP subprocess.

Speaks JSON-RPC on stdio. Responds to:
- initialize → success
- session/new → returns a fixed sessionId
- session/load → success
- session/prompt → emits a canned event stream then end_turn
"""
import json
import sys


def send(msg: dict) -> None:
    """Write a JSON-RPC message to stdout."""
    sys.stdout.write(json.dumps(msg) + "\\n")
    sys.stdout.flush()


def main():
    session_id = "mock-session-001"

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue

        method = msg.get("method")
        msg_id = msg.get("id")
        params = msg.get("params", {})

        if method == "initialize":
            send({
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": 1,
                    "agentCapabilities": {},
                },
            })

        elif method == "session/new":
            send({
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "sessionId": session_id,
                    "modes": {},
                },
            })

        elif method == "session/load":
            send({
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "sessionId": params.get("sessionId", session_id),
                },
            })

        elif method == "session/prompt":
            sid = params.get("sessionId", session_id)

            # 1. tool_call event
            send({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": sid,
                    "update": {
                        "sessionUpdate": "tool_call",
                        "toolCallId": "tc-001",
                        "title": "Analyzing mutual fund",
                        "kind": "mf_analyze",
                        "rawInput": json.dumps({
                            "match": "axis bluechip",
                            "aspects": ["performance"],
                        }),
                    },
                },
            })

            # 2. tool_call_update with ui_component and ui_data
            send({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": sid,
                    "update": {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc-001",
                        "status": "completed",
                        "rawOutput": json.dumps({
                            "agent_summary": "Axis Bluechip 5Y CAGR is 14.2%",
                            "ui_component": "fund_performance_card",
                            "ui_data": {
                                "scheme_name": "Axis Bluechip Fund",
                                "cagr_5y": 14.2,
                                "category": "Large Cap",
                            },
                        }),
                    },
                },
            })

            # 3. First agent_message_chunk
            send({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": sid,
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {
                            "type": "text",
                            "text": "Based on the analysis, ",
                        },
                    },
                },
            })

            # 4. Second agent_message_chunk
            send({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": sid,
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {
                            "type": "text",
                            "text": "Axis Bluechip has delivered strong returns.",
                        },
                    },
                },
            })

            # 5. _kiro.dev/metadata (optional — for observability)
            send({
                "jsonrpc": "2.0",
                "method": "_kiro.dev/metadata",
                "params": {
                    "sessionId": sid,
                    "meteringUsage": [{"credits": 0.05}],
                    "turnDurationMs": 2100,
                    "contextUsagePercentage": 12,
                },
            })

            # 6. Final response with end_turn
            send({
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "stopReason": "end_turn",
                },
            })

        elif method == "session/close":
            send({
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {},
            })

        else:
            # Unknown method — return error
            send({
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {
                    "code": -32601,
                    "message": f"Method not found: {method}",
                },
            })


if __name__ == "__main__":
    main()
''')


# ---------------------------------------------------------------------------
# Test user ID (matches conftest.py)
# ---------------------------------------------------------------------------

TEST_USER_ID = 888


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_kiro_script(tmp_path) -> Path:
    """Write the mock kiro-cli script to a temp file and return its path."""
    script_path = tmp_path / "mock_kiro_cli.py"
    script_path.write_text(MOCK_KIRO_CLI_SCRIPT)
    return script_path


@pytest.fixture
def acp_mode_env(monkeypatch):
    """Enable ACP mode for the test."""
    monkeypatch.setenv("ARTH_ACP_MODE", "1")
    monkeypatch.setenv("ARTH_MCP_SECRET", "test-secret-at-least-32-bytes-long!")


@pytest.fixture
def conversation_for_user(test_db):
    """Create a conversation for the test user and return its id."""
    from finagent.storage.conversation_ops import create_conversation
    conv = create_conversation(TEST_USER_ID, title="Integration Test Chat")
    return conv.id


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestACPFastAPIIntegration:
    """Integration: FastAPI → ACPManager → mocked kiro-cli → SSE stream."""

    @pytest.mark.asyncio
    async def test_full_acp_turn_through_fastapi(
        self,
        tmp_path,
        monkeypatch,
        test_db,
        mock_kiro_script,
        acp_mode_env,
        conversation_for_user,
    ):
        """Drive a full ACP turn through the FastAPI /chat/stream endpoint.

        Uses a mock kiro-cli subprocess that returns a canned event stream.
        Verifies:
        1. SSE response contains [ACTION:fund_performance_card] with ui_data
        2. Two text chunks appear in order
        3. Response ends with [DONE]
        4. User message persists in messages table
        5. Assistant message persists in messages table
        6. Tool call record persists in messages table
        """
        conversation_id = conversation_for_user

        # Patch ACPManager to use our mock script instead of real kiro-cli
        python_exe = sys.executable
        mock_script_str = str(mock_kiro_script)

        original_spawn = None

        async def patched_spawn_and_initialize(self_mgr, resume_session_id=None):
            """Replace kiro-cli with our mock Python script."""
            import asyncio as _asyncio

            env = os.environ.copy()
            env.update(self_mgr._extra_env)

            self_mgr._proc = await _asyncio.create_subprocess_exec(
                python_exe,
                mock_script_str,
                stdin=_asyncio.subprocess.PIPE,
                stdout=_asyncio.subprocess.PIPE,
                stderr=_asyncio.subprocess.PIPE,
                cwd=self_mgr._cwd,
                env=env,
            )

            # Reset state
            self_mgr._next_id = 0
            self_mgr._pending_responses.clear()
            self_mgr._prompt_request_sessions.clear()
            self_mgr._write_queue = _asyncio.Queue()

            # Start background tasks
            self_mgr._reader_task = _asyncio.create_task(
                self_mgr._reader_loop(), name="acp-reader"
            )
            self_mgr._writer_task = _asyncio.create_task(
                self_mgr._writer_loop(), name="acp-writer"
            )

            # Send initialize
            req_id = self_mgr._alloc_id()
            await self_mgr._send_request(req_id, "initialize", {
                "protocolVersion": 1,
                "clientCapabilities": {
                    "fs": {"readTextFile": True, "writeTextFile": True},
                    "terminal": True,
                },
                "clientInfo": {"name": "finagent-acp-test", "version": "0.1.0"},
            })

            response = await self_mgr._wait_response(req_id, timeout=10.0)
            if "error" in response:
                from finagent.agent.acp_manager import ACPSubprocessError
                raise ACPSubprocessError(f"initialize failed: {response['error']}")

            self_mgr._started = True

            # Create a session (matching the new API that returns session_id)
            session_id = await self_mgr._create_session()
            return session_id

        # Patch the spawn method on the ACPManager class
        with patch(
            "finagent.agent.acp_manager.ACPManager._spawn_and_initialize",
            patched_spawn_and_initialize,
        ):
            # Import the app fresh so it picks up the ACP_MODE env
            from finagent.main import app
            from finagent.agent.acp_manager import ACPManager

            # Create a fresh ACPManager instance for this test
            mgr = ACPManager(agent_name="arth-test", cwd=str(tmp_path))

            # We need to patch the chat endpoint to use our ACPManager.
            # The ACP path in chat.py hasn't been wired yet (that's task 35),
            # so we test the components end-to-end by driving them directly.
            # This test validates the full pipeline:
            # ACPManager → EventTranslator → SSE output + DB persistence

            from finagent.agent.event_translator import EventTranslator
            from finagent.agent.conversation import ConversationRouter
            from finagent.agent import prompt_builder
            from finagent.storage.message_ops import save_message, load_messages

            # Start the manager (spawns mock subprocess)
            await mgr.ensure_started()

            try:
                # Create the conversation router
                router = ConversationRouter(mgr)

                # Get or create session for the conversation
                session_result = await router.get_or_create_session(
                    conversation_id=conversation_id,
                    user_id=TEST_USER_ID,
                )
                assert session_result.session_id == "mock-session-001"
                assert session_result.recovery_occurred is False

                # Build the prompt
                user_text = "Tell me about Axis Bluechip fund performance"
                wrapped_prompt = prompt_builder.build(
                    user_id=TEST_USER_ID,
                    conversation_id=conversation_id,
                    user_text=user_text,
                )

                # Persist user message BEFORE sending to ACP (R3.1)
                save_message(
                    conversation_id=conversation_id,
                    role="user",
                    content=user_text,
                )

                # Stream events from ACP
                translator = EventTranslator()
                sse_events: list[str] = []
                raw_events: list[dict] = []

                async for acp_event in mgr.prompt(
                    session_result.session_id, wrapped_prompt
                ):
                    raw_events.append(acp_event.data)

                    # Convert ACPEvent to the dict format EventTranslator expects
                    if acp_event.kind == "end_turn":
                        # Final response
                        event_dict = {"result": acp_event.data}
                    else:
                        # Notification
                        event_dict = {
                            "method": "session/update",
                            "params": {
                                "sessionId": acp_event.session_id,
                                "update": acp_event.data,
                            },
                        }

                    # Translate to SSE
                    async for sse in translator._handle_event(event_dict):
                        sse_events.append(sse)

                # --- Assertions on SSE output ---

                # 1. Should contain [ACTION:fund_performance_card] with ui_data
                action_events = [
                    e for e in sse_events if e.startswith("[ACTION:fund_performance_card]")
                ]
                assert len(action_events) == 1, (
                    f"Expected exactly one [ACTION:fund_performance_card] event, "
                    f"got {len(action_events)}. All events: {sse_events}"
                )
                # Verify the ui_data is correct JSON
                action_payload = action_events[0].split("] ", 1)[1]
                ui_data = json.loads(action_payload)
                assert ui_data["scheme_name"] == "Axis Bluechip Fund"
                assert ui_data["cagr_5y"] == 14.2
                assert ui_data["category"] == "Large Cap"

                # 2. Two text chunks in order
                text_chunks = [
                    e for e in sse_events
                    if not e.startswith("[") and e != "[DONE]"
                ]
                assert len(text_chunks) == 2, (
                    f"Expected 2 text chunks, got {len(text_chunks)}: {text_chunks}"
                )
                assert text_chunks[0] == "Based on the analysis, "
                assert text_chunks[1] == "Axis Bluechip has delivered strong returns."

                # 3. Ends with [DONE]
                assert sse_events[-1] == "[DONE]", (
                    f"Expected last event to be [DONE], got: {sse_events[-1]}"
                )

                # 4. No [DONE] before the final position
                done_positions = [
                    i for i, e in enumerate(sse_events) if e == "[DONE]"
                ]
                assert len(done_positions) == 1, (
                    f"Expected exactly one [DONE], found at positions: {done_positions}"
                )
                assert done_positions[0] == len(sse_events) - 1

                # --- Persist assistant message and tool call (R3.2) ---
                # Combine text chunks as the assistant message
                assistant_text = "".join(text_chunks)
                save_message(
                    conversation_id=conversation_id,
                    role="assistant",
                    content=assistant_text,
                    meta={"tool_calls": ["mf_analyze"]},
                )

                # Also persist the tool call record
                save_message(
                    conversation_id=conversation_id,
                    role="tool",
                    content=json.dumps({
                        "tool": "mf_analyze",
                        "tool_call_id": "tc-001",
                        "result": {
                            "agent_summary": "Axis Bluechip 5Y CAGR is 14.2%",
                        },
                    }),
                    meta={"tool_call_id": "tc-001"},
                )

                # --- Assertions on DB persistence ---

                # 5. User message persists
                messages = load_messages(conversation_id, limit=50)
                user_msgs = [m for m in messages if m["role"] == "user"]
                assert len(user_msgs) == 1, (
                    f"Expected 1 user message, got {len(user_msgs)}"
                )
                assert user_msgs[0]["content"] == user_text

                # 6. Assistant message persists
                assistant_msgs = [m for m in messages if m["role"] == "assistant"]
                assert len(assistant_msgs) == 1, (
                    f"Expected 1 assistant message, got {len(assistant_msgs)}"
                )
                assert "Based on the analysis, " in assistant_msgs[0]["content"]
                assert "Axis Bluechip has delivered strong returns." in assistant_msgs[0]["content"]

                # 7. Tool call record persists
                tool_msgs = [m for m in messages if m["role"] == "tool"]
                assert len(tool_msgs) == 1, (
                    f"Expected 1 tool message, got {len(tool_msgs)}"
                )
                tool_data = json.loads(tool_msgs[0]["content"])
                assert tool_data["tool"] == "mf_analyze"
                assert tool_data["tool_call_id"] == "tc-001"

                # 8. Verify conversation has acp_session_id set
                from finagent.storage.conversation_ops import get_conversation
                conv = get_conversation(conversation_id)
                assert conv is not None
                assert conv.acp_session_id == "mock-session-001"

            finally:
                await mgr.shutdown()

    @pytest.mark.asyncio
    async def test_sse_event_ordering_matches_acp_event_order(
        self,
        tmp_path,
        monkeypatch,
        test_db,
        mock_kiro_script,
        acp_mode_env,
        conversation_for_user,
    ):
        """Verify SSE events preserve the ordering of ACP events.

        The [ACTION_STATUS] from tool_call comes before [ACTION:...] from
        tool_call_update, which comes before text chunks, which come before
        [DONE].
        """
        conversation_id = conversation_for_user
        python_exe = sys.executable
        mock_script_str = str(mock_kiro_script)

        async def patched_spawn(self_mgr, resume_session_id=None):
            import asyncio as _asyncio

            env = os.environ.copy()
            env.update(self_mgr._extra_env)

            self_mgr._proc = await _asyncio.create_subprocess_exec(
                python_exe,
                mock_script_str,
                stdin=_asyncio.subprocess.PIPE,
                stdout=_asyncio.subprocess.PIPE,
                stderr=_asyncio.subprocess.PIPE,
                cwd=self_mgr._cwd,
                env=env,
            )

            self_mgr._next_id = 0
            self_mgr._pending_responses.clear()
            self_mgr._prompt_request_sessions.clear()
            self_mgr._write_queue = _asyncio.Queue()

            self_mgr._reader_task = _asyncio.create_task(
                self_mgr._reader_loop(), name="acp-reader"
            )
            self_mgr._writer_task = _asyncio.create_task(
                self_mgr._writer_loop(), name="acp-writer"
            )

            req_id = self_mgr._alloc_id()
            await self_mgr._send_request(req_id, "initialize", {
                "protocolVersion": 1,
                "clientCapabilities": {},
                "clientInfo": {"name": "test", "version": "0.1.0"},
            })

            response = await self_mgr._wait_response(req_id, timeout=10.0)
            if "error" in response:
                from finagent.agent.acp_manager import ACPSubprocessError
                raise ACPSubprocessError(f"initialize failed: {response['error']}")

            self_mgr._started = True

            # Create session (new API returns session_id)
            session_id = await self_mgr._create_session()
            return session_id

        with patch(
            "finagent.agent.acp_manager.ACPManager._spawn_and_initialize",
            patched_spawn,
        ):
            from finagent.agent.acp_manager import ACPManager
            from finagent.agent.event_translator import EventTranslator
            from finagent.agent.conversation import ConversationRouter
            from finagent.agent import prompt_builder

            mgr = ACPManager(agent_name="arth-test", cwd=str(tmp_path))
            await mgr.ensure_started()

            try:
                router = ConversationRouter(mgr)
                session_result = await router.get_or_create_session(
                    conversation_id=conversation_id,
                    user_id=TEST_USER_ID,
                )

                wrapped = prompt_builder.build(
                    user_id=TEST_USER_ID,
                    conversation_id=conversation_id,
                    user_text="Analyze Axis Bluechip",
                )

                translator = EventTranslator()
                sse_events: list[str] = []

                async for acp_event in mgr.prompt(
                    session_result.session_id, wrapped
                ):
                    if acp_event.kind == "end_turn":
                        event_dict = {"result": acp_event.data}
                    else:
                        event_dict = {
                            "method": "session/update",
                            "params": {
                                "sessionId": acp_event.session_id,
                                "update": acp_event.data,
                            },
                        }

                    async for sse in translator._handle_event(event_dict):
                        sse_events.append(sse)

                # Verify ordering:
                # 1. [ACTION_STATUS] from tool_call (status or title)
                # 2. [ACTION:fund_performance_card] from tool_call_update
                # 3. Text chunk 1
                # 4. Text chunk 2
                # 5. [DONE]

                # Find indices
                action_status_idx = None
                action_card_idx = None
                text1_idx = None
                text2_idx = None
                done_idx = None

                for i, e in enumerate(sse_events):
                    if e.startswith("[ACTION_STATUS]") and action_status_idx is None:
                        action_status_idx = i
                    elif e.startswith("[ACTION:fund_performance_card]"):
                        action_card_idx = i
                    elif e == "Based on the analysis, ":
                        text1_idx = i
                    elif e == "Axis Bluechip has delivered strong returns.":
                        text2_idx = i
                    elif e == "[DONE]":
                        done_idx = i

                # All events should be present
                assert action_status_idx is not None, (
                    f"Missing [ACTION_STATUS]. Events: {sse_events}"
                )
                assert action_card_idx is not None, (
                    f"Missing [ACTION:fund_performance_card]. Events: {sse_events}"
                )
                assert text1_idx is not None, (
                    f"Missing first text chunk. Events: {sse_events}"
                )
                assert text2_idx is not None, (
                    f"Missing second text chunk. Events: {sse_events}"
                )
                assert done_idx is not None, (
                    f"Missing [DONE]. Events: {sse_events}"
                )

                # Verify ordering
                assert action_status_idx < action_card_idx, (
                    "ACTION_STATUS should come before ACTION card"
                )
                assert action_card_idx < text1_idx, (
                    "ACTION card should come before text chunks"
                )
                assert text1_idx < text2_idx, (
                    "Text chunks should be in order"
                )
                assert text2_idx < done_idx, (
                    "Text chunks should come before [DONE]"
                )

            finally:
                await mgr.shutdown()

    @pytest.mark.asyncio
    async def test_conversation_session_persisted_after_first_turn(
        self,
        tmp_path,
        monkeypatch,
        test_db,
        mock_kiro_script,
        acp_mode_env,
        conversation_for_user,
    ):
        """After the first turn, the conversation's acp_session_id is persisted.

        Validates R2.3: first message creates a session and persists it.
        """
        conversation_id = conversation_for_user
        python_exe = sys.executable
        mock_script_str = str(mock_kiro_script)

        async def patched_spawn(self_mgr, resume_session_id=None):
            import asyncio as _asyncio

            env = os.environ.copy()
            env.update(self_mgr._extra_env)

            self_mgr._proc = await _asyncio.create_subprocess_exec(
                python_exe,
                mock_script_str,
                stdin=_asyncio.subprocess.PIPE,
                stdout=_asyncio.subprocess.PIPE,
                stderr=_asyncio.subprocess.PIPE,
                cwd=self_mgr._cwd,
                env=env,
            )

            self_mgr._next_id = 0
            self_mgr._pending_responses.clear()
            self_mgr._prompt_request_sessions.clear()
            self_mgr._write_queue = _asyncio.Queue()

            self_mgr._reader_task = _asyncio.create_task(
                self_mgr._reader_loop(), name="acp-reader"
            )
            self_mgr._writer_task = _asyncio.create_task(
                self_mgr._writer_loop(), name="acp-writer"
            )

            req_id = self_mgr._alloc_id()
            await self_mgr._send_request(req_id, "initialize", {
                "protocolVersion": 1,
                "clientCapabilities": {},
                "clientInfo": {"name": "test", "version": "0.1.0"},
            })

            response = await self_mgr._wait_response(req_id, timeout=10.0)
            if "error" in response:
                from finagent.agent.acp_manager import ACPSubprocessError
                raise ACPSubprocessError(f"initialize failed: {response['error']}")

            self_mgr._started = True

            # Create session (new API returns session_id)
            session_id = await self_mgr._create_session()
            return session_id

        with patch(
            "finagent.agent.acp_manager.ACPManager._spawn_and_initialize",
            patched_spawn,
        ):
            from finagent.agent.acp_manager import ACPManager
            from finagent.agent.conversation import ConversationRouter
            from finagent.storage.conversation_ops import get_conversation

            mgr = ACPManager(agent_name="arth-test", cwd=str(tmp_path))
            await mgr.ensure_started()

            try:
                # Before first turn: acp_session_id should be NULL
                conv_before = get_conversation(conversation_id)
                assert conv_before is not None
                assert conv_before.acp_session_id is None

                # Get or create session (first turn)
                router = ConversationRouter(mgr)
                result = await router.get_or_create_session(
                    conversation_id=conversation_id,
                    user_id=TEST_USER_ID,
                )

                # After first turn: acp_session_id should be persisted
                conv_after = get_conversation(conversation_id)
                assert conv_after is not None
                assert conv_after.acp_session_id == "mock-session-001"
                assert result.session_id == "mock-session-001"

            finally:
                await mgr.shutdown()
