"""LLM E2E test: kiro-cli acp --agent arth-test calls goal_manage MCP tool.

Drives a single ACP turn through `kiro-cli acp --agent arth-test` against a
temp DB. The prompt instructs the agent to create a goal via `goal_manage`.
Asserts the goal lands in the temp DB and the turn ends with
`stopReason: "end_turn"`.

Marked @pytest.mark.e2e — skipped by default; runnable via `pytest -m e2e`.

Validates: Requirement 1.1, 1.2, 1.4, 5.1, 5.4, 6.2, 6.3, 13.1, 13.3
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

# Timeout for the entire ACP turn (seconds). LLM turns can be slow.
ACP_TURN_TIMEOUT = 120
# Timeout for session/new response (MCP server init can be slow)
SESSION_NEW_TIMEOUT = 60

TEST_MCP_SECRET = "e2e-test-secret-at-least-32-bytes-long!"
TEST_USER_ID = 1


def _kiro_cli_available() -> bool:
    """Check if kiro-cli is available on PATH."""
    return shutil.which("kiro-cli") is not None


@pytest.mark.e2e
@pytest.mark.skipif(not _kiro_cli_available(), reason="kiro-cli not found on PATH")
class TestACPE2EGoalCreate:
    """E2E: kiro-cli acp --agent arth-test creates a goal via MCP tool."""

    @pytest.fixture
    def e2e_db(self, tmp_path):
        """Create a temp SQLite DB with migrations applied and a test user.

        Returns the path to the DB file.
        """
        db_path = tmp_path / "e2e_test.db"
        db_url = f"sqlite:///{db_path}"

        os.environ["DATABASE_URL"] = db_url

        from finagent.storage.database import reset_engine, init_db
        reset_engine()
        init_db()

        from finagent.storage import get_or_create_user, set_user_access_status
        uid = get_or_create_user(
            "e2e-google-id", "e2e@test.local", "E2E Test User"
        )
        set_user_access_status(uid, "active")

        # Create a default conversation for the user (required by HMAC envelope)
        from finagent.storage.conversation_ops import create_conversation
        create_conversation(uid, title="E2E Test Conversation")

        yield db_path

        reset_engine()
        if "DATABASE_URL" in os.environ:
            del os.environ["DATABASE_URL"]

    @pytest.fixture
    def agent_config(self, e2e_db, tmp_path):
        """Install arth-test agent config pointing at the temp DB.

        Creates a temporary ~/.kiro/agents/arth-test.json that points the
        MCP server at the temp DB. Restores the original on teardown.
        """
        agents_dir = Path.home() / ".kiro" / "agents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        config_path = agents_dir / "arth-test.json"

        # Back up existing config if present
        backup_path = None
        if config_path.exists():
            backup_path = tmp_path / "arth-test.json.bak"
            shutil.copy2(config_path, backup_path)

        # Resolve the Python interpreter (prefer project venv)
        src_dir = Path(__file__).resolve().parent.parent.parent
        venv_python = src_dir / ".venv" / "bin" / "python"
        python_path = str(venv_python) if venv_python.exists() else sys.executable

        config = {
            "name": "arth-test",
            "description": "Arth — E2E test agent (temp DB)",
            "model": "claude-sonnet-4.6",
            "mcpServers": {
                "arth-tools": {
                    "command": python_path,
                    "args": ["-m", "finagent.mcp_server"],
                    "env": {
                        "ARTH_DB_PATH": str(e2e_db),
                        "ARTH_MCP_SECRET": TEST_MCP_SECRET,
                    },
                }
            },
            "tools": ["@arth-tools"],
            "allowedTools": ["@arth-tools"],
            "useLegacyMcpJson": False,
        }

        config_path.write_text(json.dumps(config, indent=2) + "\n")

        yield config_path

        # Restore original config or remove the test one
        if backup_path and backup_path.exists():
            shutil.copy2(backup_path, config_path)
        elif config_path.exists():
            config_path.unlink()

    @pytest.mark.asyncio
    async def test_acp_turn_creates_goal_via_mcp_tool(self, e2e_db, agent_config):
        """Drive one ACP turn that creates a goal; verify it lands in the DB.

        Steps:
        1. Spawn kiro-cli acp --agent arth-test --trust-all-tools
        2. Send initialize handshake
        3. Send session/new
        4. Send session/prompt instructing the agent to create a goal
        5. Wait for stopReason: "end_turn"
        6. Verify the goal exists in the temp DB
        """
        src_dir = str(Path(__file__).resolve().parent.parent.parent)

        proc = await asyncio.create_subprocess_exec(
            "kiro-cli", "acp", "--agent", "arth-test", "--trust-all-tools",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=src_dir,
        )

        received: list[dict] = []
        stderr_lines: list[str] = []

        async def read_stdout():
            """Read JSON-RPC messages from kiro-cli stdout."""
            assert proc.stdout is not None
            while True:
                line = await proc.stdout.readline()
                if not line:
                    return
                text = line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    msg = json.loads(text)
                    received.append(msg)
                except json.JSONDecodeError:
                    pass  # Non-JSON output (debug logs, etc.)

        async def read_stderr():
            """Drain stderr to prevent buffer deadlock."""
            assert proc.stderr is not None
            while True:
                line = await proc.stderr.readline()
                if not line:
                    return
                stderr_lines.append(
                    line.decode("utf-8", errors="replace").strip()
                )

        async def send(msg: dict) -> None:
            """Send a JSON-RPC message to kiro-cli stdin."""
            assert proc.stdin is not None
            data = (json.dumps(msg) + "\n").encode("utf-8")
            proc.stdin.write(data)
            await proc.stdin.drain()

        async def wait_for_response(msg_id: int, timeout: float) -> dict | None:
            """Wait for a JSON-RPC response with the given id."""
            deadline = asyncio.get_event_loop().time() + timeout
            while asyncio.get_event_loop().time() < deadline:
                for m in received:
                    if m.get("id") == msg_id and ("result" in m or "error" in m):
                        return m
                await asyncio.sleep(0.3)
            return None

        # Start reader tasks
        stdout_task = asyncio.create_task(read_stdout())
        stderr_task = asyncio.create_task(read_stderr())

        try:
            # --- Step 1: Initialize ---
            await send({
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {
                    "protocolVersion": 1,
                    "clientCapabilities": {
                        "fs": {"readTextFile": True, "writeTextFile": True},
                        "terminal": True,
                    },
                    "clientInfo": {"name": "e2e-test", "version": "1.0.0"},
                },
            })

            init_resp = await wait_for_response(0, timeout=30)
            assert init_resp is not None, (
                f"No initialize response within 30s. "
                f"stderr: {stderr_lines[:5]}"
            )
            assert "result" in init_resp, (
                f"Initialize failed: {init_resp}"
            )

            # --- Step 2: session/new ---
            await send({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session/new",
                "params": {"cwd": src_dir, "mcpServers": []},
            })

            session_resp = await wait_for_response(1, timeout=SESSION_NEW_TIMEOUT)
            assert session_resp is not None, (
                f"No session/new response within {SESSION_NEW_TIMEOUT}s. "
                f"stderr: {stderr_lines[:5]}"
            )
            assert "result" in session_resp, (
                f"session/new failed: {session_resp}"
            )
            session_id = session_resp["result"].get("sessionId")
            assert session_id, f"No sessionId in response: {session_resp}"

            # --- Step 3: session/prompt — ask agent to create a goal ---
            # Build an HMAC envelope the agent can pass to the MCP tool
            from finagent.agent.hmac_envelope import make_envelope
            envelope = make_envelope(
                TEST_MCP_SECRET.encode("utf-8"),
                user_id=TEST_USER_ID,
                conversation_id=1,
            )

            prompt_text = (
                f"You have access to the goal_manage tool. "
                f"Please create a goal with these exact parameters:\n"
                f"- action: create\n"
                f"- goal_name: E2E Retirement Fund\n"
                f"- target_amount: 5000000\n"
                f"- target_date: 2045-01-01\n"
                f"- user_id: {TEST_USER_ID}\n"
                f"- envelope: {json.dumps(envelope)}\n\n"
                f"Call the goal_manage tool now with these parameters. "
                f"Do not ask for confirmation."
            )

            await send({
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session/prompt",
                "params": {
                    "sessionId": session_id,
                    "prompt": [{"type": "text", "text": prompt_text}],
                },
            })

            # --- Step 4: Wait for end_turn ---
            turn_resp = await wait_for_response(2, timeout=ACP_TURN_TIMEOUT)
            assert turn_resp is not None, (
                f"No session/prompt response within {ACP_TURN_TIMEOUT}s. "
                f"Received {len(received)} messages. "
                f"stderr tail: {stderr_lines[-5:]}"
            )

            # The final response should have stopReason: "end_turn"
            result = turn_resp.get("result", {})
            stop_reason = result.get("stopReason")
            assert stop_reason == "end_turn", (
                f"Expected stopReason='end_turn', got '{stop_reason}'. "
                f"Full result: {json.dumps(result)[:500]}"
            )

            # --- Step 5: Verify a tool_call event was emitted ---
            tool_call_events = [
                m for m in received
                if m.get("method") == "session/update"
                and (m.get("params", {}).get("update", {})
                     .get("sessionUpdate") == "tool_call")
            ]
            assert len(tool_call_events) > 0, (
                "Expected at least one tool_call event during the turn. "
                f"Event types seen: {_summarize_events(received)}"
            )

            # --- Step 6: Verify the goal landed in the temp DB ---
            os.environ["DATABASE_URL"] = f"sqlite:///{e2e_db}"
            from finagent.storage.database import reset_engine, get_session
            from finagent.storage.models import Goal as GoalModel
            from sqlalchemy import select

            reset_engine()

            with get_session() as session:
                goals = session.execute(
                    select(GoalModel).where(
                        GoalModel.user_id == TEST_USER_ID
                    )
                ).scalars().all()

            assert len(goals) >= 1, (
                f"Expected at least 1 goal in DB after ACP turn, "
                f"found {len(goals)}. "
                f"Tool call events: {len(tool_call_events)}"
            )

            # Verify the goal has the expected name
            goal_names = [g.name for g in goals]
            assert any("E2E Retirement Fund" in (name or "") for name in goal_names), (
                f"Expected a goal named 'E2E Retirement Fund', "
                f"found: {goal_names}"
            )

            reset_engine()

        finally:
            # Cleanup: terminate kiro-cli
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=10)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()

            stdout_task.cancel()
            stderr_task.cancel()


def _summarize_events(messages: list[dict]) -> dict[str, int]:
    """Summarize received ACP events by type for debugging."""
    counts: dict[str, int] = {}
    for m in messages:
        if m.get("method") == "session/update":
            kind = (
                m.get("params", {})
                .get("update", {})
                .get("sessionUpdate", "unknown")
            )
            counts[kind] = counts.get(kind, 0) + 1
        elif "result" in m or "error" in m:
            counts["response"] = counts.get("response", 0) + 1
        else:
            method = m.get("method", "unknown")
            counts[method] = counts.get(method, 0) + 1
    return counts
