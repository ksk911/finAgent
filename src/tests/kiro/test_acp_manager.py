"""Unit tests for ACPManager — subprocess lifecycle, session management, event demux.

Tests use a mock subprocess (FakeProcess) that speaks the JSON-RPC ACP protocol
over in-memory streams, avoiding any real kiro-cli dependency.
"""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest

from finagent.kiro.acp_manager import (
    ACPEvent,
    ACPManager,
    ACPNotStartedError,
    ACPSessionLostError,
    ACPSubprocessError,
    SessionState,
    _SessionEntry,
)


# ---------------------------------------------------------------------------
# Helpers — fake subprocess that speaks JSON-RPC
# ---------------------------------------------------------------------------


class FakeStdin:
    """Writable stream that captures what the ACPManager sends."""

    def __init__(self) -> None:
        self.written: list[bytes] = []
        self._closed = False

    def write(self, data: bytes) -> None:
        self.written.append(data)

    async def drain(self) -> None:
        pass

    def close(self) -> None:
        self._closed = True

    @property
    def messages(self) -> list[dict]:
        """Parse all written messages."""
        msgs = []
        for chunk in self.written:
            for line in chunk.decode().strip().split("\n"):
                if line.strip():
                    msgs.append(json.loads(line))
        return msgs


class FakeStdout:
    """Readable stream that feeds canned responses to the ACPManager."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[bytes] = asyncio.Queue()
        self._closed = False

    def feed(self, msg: dict) -> None:
        """Enqueue a JSON-RPC message to be read by the reader loop."""
        line = (json.dumps(msg) + "\n").encode("utf-8")
        self._queue.put_nowait(line)

    def close(self) -> None:
        """Signal EOF."""
        self._closed = True
        self._queue.put_nowait(b"")

    async def readline(self) -> bytes:
        data = await self._queue.get()
        return data


class FakeStderr:
    """Stderr stream — always returns EOF."""

    async def readline(self) -> bytes:
        # Block forever (stderr is not used in tests)
        await asyncio.sleep(3600)
        return b""


class FakeProcess:
    """Mock asyncio.subprocess.Process for testing ACPManager."""

    def __init__(self) -> None:
        self.stdin = FakeStdin()
        self.stdout = FakeStdout()
        self.stderr = FakeStderr()
        self.returncode: int | None = None
        self._terminated = False

    def terminate(self) -> None:
        self._terminated = True
        self.returncode = -15
        self.stdout.close()

    def kill(self) -> None:
        self.returncode = -9
        self.stdout.close()

    async def wait(self) -> int:
        if self.returncode is not None:
            return self.returncode
        await asyncio.sleep(0.01)
        return 0


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def fake_proc() -> FakeProcess:
    return FakeProcess()


@pytest.fixture
def manager() -> ACPManager:
    return ACPManager(agent_name="arth-test", cwd="/tmp/test")


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestEnsureStarted:
    """Tests for ensure_started() — subprocess spawn and initialize handshake."""

    @pytest.mark.asyncio
    async def test_spawns_subprocess_and_initializes(self, manager, fake_proc):
        """ensure_started() spawns kiro-cli and completes the initialize handshake."""
        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            # Schedule the initialize response after a short delay
            async def respond():
                await asyncio.sleep(0.05)
                # The first message sent will be initialize with id=0
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0",
                    "id": 0,
                    "result": {"protocolVersion": 1, "agentCapabilities": {}},
                })

            asyncio.create_task(respond())
            await manager.ensure_started()

            assert manager.is_alive
            mock_exec.assert_called_once()
            # Verify kiro-cli was called with correct args
            call_args = mock_exec.call_args
            assert "kiro-cli" in call_args[0]
            assert "acp" in call_args[0]
            assert "--agent" in call_args[0]
            assert "arth-test" in call_args[0]

        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_idempotent_when_already_started(self, manager, fake_proc):
        """Calling ensure_started() twice does not spawn a second subprocess."""
        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            async def respond():
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0",
                    "id": 0,
                    "result": {"protocolVersion": 1},
                })

            asyncio.create_task(respond())
            await manager.ensure_started()

            # Second call should be a no-op
            await manager.ensure_started()
            assert mock_exec.call_count == 1

        await manager.shutdown()


class TestNewSession:
    """Tests for new_session() — creating ACP sessions."""

    @pytest.mark.asyncio
    async def test_creates_session_and_returns_id(self, manager, fake_proc):
        """new_session() sends session/new and returns the sessionId."""
        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            async def respond():
                await asyncio.sleep(0.05)
                # initialize response
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 0,
                    "result": {"protocolVersion": 1},
                })
                await asyncio.sleep(0.05)
                # session/new response
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 1,
                    "result": {"sessionId": "sess-abc-123", "modes": {}},
                })

            asyncio.create_task(respond())
            await manager.ensure_started()
            session_id = await manager.new_session()

            assert session_id == "sess-abc-123"
            assert session_id in manager._sessions
            assert manager._sessions[session_id].state == SessionState.ACTIVE

        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_raises_when_not_started(self, manager):
        """new_session() raises ACPNotStartedError if subprocess not running."""
        with pytest.raises(ACPNotStartedError):
            await manager.new_session()


class TestLoadSession:
    """Tests for load_session() — loading existing sessions."""

    @pytest.mark.asyncio
    async def test_load_success(self, manager, fake_proc):
        """load_session() returns True when session loads successfully."""
        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            async def respond():
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 0,
                    "result": {"protocolVersion": 1},
                })
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 1,
                    "result": {"sessionId": "sess-existing"},
                })

            asyncio.create_task(respond())
            await manager.ensure_started()
            result = await manager.load_session("sess-existing")

            assert result is True
            assert "sess-existing" in manager._sessions

        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_load_failure_returns_false(self, manager, fake_proc):
        """load_session() returns False when session is not found."""
        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            async def respond():
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 0,
                    "result": {"protocolVersion": 1},
                })
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 1,
                    "error": {"code": -32000, "message": "Session not found"},
                })

            asyncio.create_task(respond())
            await manager.ensure_started()
            result = await manager.load_session("sess-gone")

            assert result is False

        await manager.shutdown()


class TestPrompt:
    """Tests for prompt() — streaming events from a session turn."""

    @pytest.mark.asyncio
    async def test_streams_events_until_end_turn(self, manager, fake_proc):
        """prompt() yields ACPEvents and terminates on end_turn."""
        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            session_id = "sess-prompt-test"

            async def respond():
                await asyncio.sleep(0.05)
                # initialize
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 0,
                    "result": {"protocolVersion": 1},
                })
                await asyncio.sleep(0.05)
                # session/new
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 1,
                    "result": {"sessionId": session_id},
                })
                await asyncio.sleep(0.1)
                # session/update notifications for the prompt
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {
                        "sessionId": session_id,
                        "update": {
                            "sessionUpdate": "agent_message_chunk",
                            "content": {"type": "text", "text": "Hello "},
                        },
                    },
                })
                await asyncio.sleep(0.02)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {
                        "sessionId": session_id,
                        "update": {
                            "sessionUpdate": "agent_message_chunk",
                            "content": {"type": "text", "text": "world!"},
                        },
                    },
                })
                await asyncio.sleep(0.02)
                # Final response with end_turn
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 2,
                    "result": {"stopReason": "end_turn"},
                })

            asyncio.create_task(respond())
            await manager.ensure_started()
            await manager.new_session()

            events: list[ACPEvent] = []
            async for event in manager.prompt(session_id, "Hello"):
                events.append(event)

            assert len(events) == 3
            assert events[0].kind == "agent_message_chunk"
            assert events[0].data["content"]["text"] == "Hello "
            assert events[1].kind == "agent_message_chunk"
            assert events[1].data["content"]["text"] == "world!"
            assert events[2].kind == "end_turn"
            assert events[2].data.get("stopReason") == "end_turn"

        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_tool_call_events(self, manager, fake_proc):
        """prompt() correctly yields tool_call and tool_call_update events."""
        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            session_id = "sess-tool-test"

            async def respond():
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 0,
                    "result": {"protocolVersion": 1},
                })
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 1,
                    "result": {"sessionId": session_id},
                })
                await asyncio.sleep(0.1)
                # tool_call
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {
                        "sessionId": session_id,
                        "update": {
                            "sessionUpdate": "tool_call",
                            "toolCallId": "tc-1",
                            "title": "goal_manage",
                            "kind": "mcp",
                            "rawInput": json.dumps({"action": "create", "goal_name": "Retirement"}),
                        },
                    },
                })
                await asyncio.sleep(0.02)
                # tool_call_update (completed)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {
                        "sessionId": session_id,
                        "update": {
                            "sessionUpdate": "tool_call_update",
                            "toolCallId": "tc-1",
                            "status": "completed",
                            "rawOutput": json.dumps({
                                "agent_summary": "Goal created",
                                "ui_data": {"id": 1},
                                "ui_component": "goal_card",
                            }),
                        },
                    },
                })
                await asyncio.sleep(0.02)
                # agent message
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {
                        "sessionId": session_id,
                        "update": {
                            "sessionUpdate": "agent_message_chunk",
                            "content": {"type": "text", "text": "Done!"},
                        },
                    },
                })
                await asyncio.sleep(0.02)
                # end_turn
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 2,
                    "result": {"stopReason": "end_turn"},
                })

            asyncio.create_task(respond())
            await manager.ensure_started()
            await manager.new_session()

            events: list[ACPEvent] = []
            async for event in manager.prompt(session_id, "Create a retirement goal"):
                events.append(event)

            kinds = [e.kind for e in events]
            assert kinds == ["tool_call", "tool_call_update", "agent_message_chunk", "end_turn"]
            assert events[0].data["toolCallId"] == "tc-1"
            assert events[1].data["status"] == "completed"

        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_raises_on_unknown_session(self, manager, fake_proc):
        """prompt() raises KeyError for an untracked session."""
        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            async def respond():
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 0,
                    "result": {"protocolVersion": 1},
                })

            asyncio.create_task(respond())
            await manager.ensure_started()

            with pytest.raises(KeyError):
                async for _ in manager.prompt("nonexistent", "hi"):
                    pass

        await manager.shutdown()


class TestSubprocessDeath:
    """Tests for failure handling when the subprocess exits unexpectedly."""

    @pytest.mark.asyncio
    async def test_marks_sessions_for_reload_on_death(self, manager, fake_proc):
        """When subprocess dies, all sessions are marked NEEDS_RELOAD."""
        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            session_id = "sess-death-test"

            async def respond():
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 0,
                    "result": {"protocolVersion": 1},
                })
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 1,
                    "result": {"sessionId": session_id},
                })
                await asyncio.sleep(0.1)
                # Simulate subprocess death
                fake_proc.returncode = 1
                fake_proc.stdout.close()

            asyncio.create_task(respond())
            await manager.ensure_started()
            await manager.new_session()

            # Give the reader loop time to detect EOF
            await asyncio.sleep(0.3)

            entry = manager._sessions.get(session_id)
            assert entry is not None
            assert entry.state == SessionState.NEEDS_RELOAD

        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_prompt_raises_on_needs_reload(self, manager, fake_proc):
        """prompt() raises ACPSessionLostError if session needs reload."""
        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            session_id = "sess-reload-test"

            async def respond():
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 0,
                    "result": {"protocolVersion": 1},
                })
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 1,
                    "result": {"sessionId": session_id},
                })

            asyncio.create_task(respond())
            await manager.ensure_started()
            await manager.new_session()

            # Manually mark as needing reload
            manager._sessions[session_id].state = SessionState.NEEDS_RELOAD

            with pytest.raises(ACPSessionLostError):
                async for _ in manager.prompt(session_id, "hi"):
                    pass

        await manager.shutdown()


class TestShutdown:
    """Tests for shutdown() — clean teardown."""

    @pytest.mark.asyncio
    async def test_shutdown_terminates_subprocess(self, manager, fake_proc):
        """shutdown() terminates the subprocess and clears state."""
        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            async def respond():
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 0,
                    "result": {"protocolVersion": 1},
                })

            asyncio.create_task(respond())
            await manager.ensure_started()
            assert manager.is_alive

            await manager.shutdown()
            assert not manager.is_alive
            assert fake_proc._terminated
            assert len(manager._sessions) == 0

    @pytest.mark.asyncio
    async def test_shutdown_idempotent(self, manager):
        """shutdown() is safe to call even if never started."""
        await manager.shutdown()  # Should not raise


class TestReleaseSession:
    """Tests for release_session() — freeing sessions from memory."""

    @pytest.mark.asyncio
    async def test_release_removes_from_tracking(self, manager, fake_proc):
        """release_session() removes the session from _sessions."""
        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            async def respond():
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 0,
                    "result": {"protocolVersion": 1},
                })
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 1,
                    "result": {"sessionId": "sess-release"},
                })

            asyncio.create_task(respond())
            await manager.ensure_started()
            await manager.new_session()

            assert "sess-release" in manager._sessions
            await manager.release_session("sess-release")
            assert "sess-release" not in manager._sessions

        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_release_noop_for_unknown_session(self, manager, fake_proc):
        """release_session() is a no-op for sessions not tracked."""
        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            async def respond():
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 0,
                    "result": {"protocolVersion": 1},
                })

            asyncio.create_task(respond())
            await manager.ensure_started()

            # Should not raise
            await manager.release_session("nonexistent")

        await manager.shutdown()


class TestCloseSession:
    """Tests for close_session() — closing on kiro-cli and releasing locally."""

    @pytest.mark.asyncio
    async def test_close_sends_rpc_and_releases(self, manager, fake_proc):
        """close_session() sends session/close to kiro-cli and removes locally."""
        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            session_id = "sess-close-test"

            async def respond():
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 0,
                    "result": {"protocolVersion": 1},
                })
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 1,
                    "result": {"sessionId": session_id},
                })
                await asyncio.sleep(0.1)
                # Respond to session/close (id=2)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 2,
                    "result": {},
                })

            asyncio.create_task(respond())
            await manager.ensure_started()
            await manager.new_session()

            assert session_id in manager._sessions
            await manager.close_session(session_id)
            assert session_id not in manager._sessions

            # Verify session/close was sent
            msgs = fake_proc.stdin.messages
            close_msgs = [m for m in msgs if m.get("method") == "session/close"]
            assert len(close_msgs) == 1
            assert close_msgs[0]["params"]["sessionId"] == session_id

        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_close_still_releases_when_subprocess_dead(self, manager, fake_proc):
        """close_session() releases locally even if subprocess is not running."""
        # Manually add a session without starting
        manager._sessions["orphan-sess"] = _SessionEntry(session_id="orphan-sess")

        # close_session should not raise even though subprocess isn't running
        await manager.close_session("orphan-sess")
        assert "orphan-sess" not in manager._sessions


class TestEviction:
    """Tests for LRU idle session eviction."""

    @pytest.mark.asyncio
    async def test_evicts_oldest_idle_sessions(self, fake_proc):
        """Sessions over max_sessions are evicted oldest-first."""
        # Create a manager with max_sessions=2 and very short idle timeout
        mgr = ACPManager(
            agent_name="arth-test",
            cwd="/tmp/test",
            max_sessions=2,
            idle_timeout_s=0.0,  # Everything is immediately evictable
        )

        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            req_counter = [0]

            async def respond():
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 0,
                    "result": {"protocolVersion": 1},
                })
                # Respond to 3 session/new calls
                for i in range(1, 4):
                    await asyncio.sleep(0.05)
                    fake_proc.stdout.feed({
                        "jsonrpc": "2.0", "id": i,
                        "result": {"sessionId": f"sess-{i}"},
                    })

            asyncio.create_task(respond())
            await mgr.ensure_started()

            # Create first two sessions — should be fine
            s1 = await mgr.new_session()
            assert s1 == "sess-1"
            # Artificially age session 1
            mgr._sessions[s1].last_active_at -= 100

            s2 = await mgr.new_session()
            assert s2 == "sess-2"
            # Artificially age session 2 (but less than s1)
            mgr._sessions[s2].last_active_at -= 50

            assert mgr.active_session_count == 2

            # Third session should trigger eviction of the oldest (sess-1)
            s3 = await mgr.new_session()
            assert s3 == "sess-3"

            # sess-1 should have been evicted (oldest idle)
            assert "sess-1" not in mgr._sessions
            # sess-2 and sess-3 remain
            assert "sess-2" in mgr._sessions
            assert "sess-3" in mgr._sessions
            assert mgr.active_session_count == 2

        await mgr.shutdown()

    @pytest.mark.asyncio
    async def test_does_not_evict_in_flight_sessions(self, fake_proc):
        """Sessions with an active prompt() call are never evicted."""
        mgr = ACPManager(
            agent_name="arth-test",
            cwd="/tmp/test",
            max_sessions=1,
            idle_timeout_s=0.0,
        )

        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            async def respond():
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 0,
                    "result": {"protocolVersion": 1},
                })
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 1,
                    "result": {"sessionId": "sess-inflight"},
                })
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 2,
                    "result": {"sessionId": "sess-new"},
                })

            asyncio.create_task(respond())
            await mgr.ensure_started()

            await mgr.new_session()
            # Mark sess-inflight as in-flight (simulating an active prompt)
            mgr._sessions["sess-inflight"].in_flight = True
            mgr._sessions["sess-inflight"].last_active_at -= 100

            # Adding another session should NOT evict the in-flight one
            await mgr.new_session()

            # Both should still be tracked (in-flight is protected)
            assert "sess-inflight" in mgr._sessions
            assert "sess-new" in mgr._sessions

        await mgr.shutdown()

    @pytest.mark.asyncio
    async def test_no_eviction_when_under_limit(self, fake_proc):
        """No eviction happens when session count is within max_sessions."""
        mgr = ACPManager(
            agent_name="arth-test",
            cwd="/tmp/test",
            max_sessions=10,
            idle_timeout_s=0.0,
        )

        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = fake_proc

            async def respond():
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 0,
                    "result": {"protocolVersion": 1},
                })
                await asyncio.sleep(0.05)
                fake_proc.stdout.feed({
                    "jsonrpc": "2.0", "id": 1,
                    "result": {"sessionId": "sess-ok"},
                })

            asyncio.create_task(respond())
            await mgr.ensure_started()
            await mgr.new_session()

            assert mgr.active_session_count == 1
            assert "sess-ok" in mgr._sessions

        await mgr.shutdown()


# ---------------------------------------------------------------------------
# Tool-call observability — log content + correlation
# ---------------------------------------------------------------------------


class TestToolCallObservability:
    """The dispatch path emits actionable single-line logs that correlate
    each tool_call_update with its originating tool_call (by toolCallId).

    These tests target ``_dispatch_session_update`` and ``_log_tool_call_update``
    directly so they don't need a live subprocess.
    """

    def _msg(self, session_id: str, update: dict) -> dict:
        return {
            "method": "session/update",
            "params": {"sessionId": session_id, "update": update},
        }

    def _start_call(self, mgr, *, tool_call_id: str, title: str, tool_input: dict) -> None:
        mgr._dispatch_session_update(
            self._msg(
                "sess-x",
                {
                    "sessionUpdate": "tool_call",
                    "toolCallId": tool_call_id,
                    "title": title,
                    "input": tool_input,
                },
            )
        )

    def test_tool_call_start_records_inflight_with_input(self, manager: ACPManager) -> None:
        self._start_call(
            manager,
            tool_call_id="tc-1",
            title="@arth-tools/mf_search",
            tool_input={"query": "liquid", "direct_only": True},
        )

        entry = manager._inflight_tool_calls["tc-1"]
        assert entry["title"] == "@arth-tools/mf_search"
        assert entry["input"] == {"query": "liquid", "direct_only": True}
        assert entry["started_at"] is not None

    def test_failed_status_logs_warning_with_input(
        self, manager: ACPManager, caplog
    ) -> None:
        """Failed tool calls log at WARNING with the input that caused the failure."""
        self._start_call(
            manager,
            tool_call_id="tc-2",
            title="Fetching web content",
            tool_input={"url": "https://example.com/bad"},
        )

        with caplog.at_level("WARNING", logger="finagent.kiro.acp_manager"):
            manager._dispatch_session_update(
                self._msg(
                    "sess-x",
                    {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc-2",
                        "status": "failed",
                    },
                )
            )

        warnings = [r for r in caplog.records if r.levelname == "WARNING"]
        assert any("FAILED" in r.message for r in warnings), (
            f"expected a FAILED warning, got: {[r.message for r in warnings]}"
        )
        # Input must be on the same line so operators don't have to grep
        # across rows by toolCallId.
        assert any("https://example.com/bad" in r.message for r in warnings)

    def test_failed_status_includes_error_text_from_content_items(
        self, manager: ACPManager, caplog
    ) -> None:
        """When kiro-cli returns its error inside items[].Text, surface it."""
        self._start_call(
            manager,
            tool_call_id="tc-3",
            title="Fetching web content",
            tool_input={"url": "https://x"},
        )

        raw_output = json.dumps(
            {"items": [{"Text": "URL is not in the trusted list."}]}
        )

        with caplog.at_level("WARNING", logger="finagent.kiro.acp_manager"):
            manager._dispatch_session_update(
                self._msg(
                    "sess-x",
                    {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc-3",
                        "status": "failed",
                        "rawOutput": raw_output,
                    },
                )
            )

        msgs = [r.message for r in caplog.records if r.levelname == "WARNING"]
        assert any("URL is not in the trusted list" in m for m in msgs)

    def test_completed_status_logs_info_with_summary(
        self, manager: ACPManager, caplog
    ) -> None:
        self._start_call(
            manager,
            tool_call_id="tc-4",
            title="@arth-tools/mf_search",
            tool_input={"query": "liquid"},
        )

        raw_output = json.dumps({"agent_summary": "Found 5 funds matching 'liquid'"})

        with caplog.at_level("INFO", logger="finagent.kiro.acp_manager"):
            manager._dispatch_session_update(
                self._msg(
                    "sess-x",
                    {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc-4",
                        "status": "completed",
                        "rawOutput": raw_output,
                    },
                )
            )

        infos = [r.message for r in caplog.records if r.levelname == "INFO"]
        assert any("tool_call OK" in m for m in infos), (
            f"expected an OK info line, got: {infos}"
        )
        assert any("Found 5 funds" in m for m in infos)

    def test_completed_with_tool_error_envelope_is_warning(
        self, manager: ACPManager, caplog
    ) -> None:
        """A 'completed' transport status with an in-payload error envelope
        is still surfaced at WARNING — the tool body reported a problem."""
        self._start_call(
            manager,
            tool_call_id="tc-5",
            title="@arth-tools/mf_search",
            tool_input={"query": "xyz"},
        )

        raw_output = json.dumps({
            "error": True,
            "error_type": "not_found",
            "message": "No mutual funds found matching 'xyz'.",
        })

        with caplog.at_level("WARNING", logger="finagent.kiro.acp_manager"):
            manager._dispatch_session_update(
                self._msg(
                    "sess-x",
                    {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc-5",
                        "status": "completed",
                        "rawOutput": raw_output,
                    },
                )
            )

        warnings = [r.message for r in caplog.records if r.levelname == "WARNING"]
        assert any("returned error" in m for m in warnings)
        assert any("No mutual funds found" in m for m in warnings)

    def test_terminal_status_releases_inflight_entry(
        self, manager: ACPManager
    ) -> None:
        self._start_call(
            manager,
            tool_call_id="tc-6",
            title="t",
            tool_input={},
        )
        assert "tc-6" in manager._inflight_tool_calls

        manager._dispatch_session_update(
            self._msg(
                "sess-x",
                {
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": "tc-6",
                    "status": "completed",
                },
            )
        )
        assert "tc-6" not in manager._inflight_tool_calls

    def test_non_terminal_status_keeps_inflight_entry(
        self, manager: ACPManager
    ) -> None:
        """A 'running' update should not release the entry — more updates
        will follow."""
        self._start_call(
            manager,
            tool_call_id="tc-7",
            title="t",
            tool_input={},
        )

        manager._dispatch_session_update(
            self._msg(
                "sess-x",
                {
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": "tc-7",
                    "status": "running",
                },
            )
        )
        assert "tc-7" in manager._inflight_tool_calls

    def test_update_without_matching_start_does_not_crash(
        self, manager: ACPManager, caplog
    ) -> None:
        """An update for a toolCallId we never saw a start for shouldn't
        raise — it should still log something the operator can read."""
        with caplog.at_level("WARNING", logger="finagent.kiro.acp_manager"):
            manager._dispatch_session_update(
                self._msg(
                    "sess-x",
                    {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "ghost",
                        "status": "failed",
                    },
                )
            )

        # No exception is the main assertion; just confirm we still logged
        # something that mentions the id.
        warnings = [r.message for r in caplog.records if r.levelname == "WARNING"]
        assert any("ghost" in m for m in warnings)
