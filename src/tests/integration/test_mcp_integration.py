"""Integration test: MCP server boot → tools/list → tool call → DB write.

Spins up `python -m finagent.mcp_server` as a subprocess with ARTH_DB_PATH
and ARTH_MCP_SECRET set to test values. Speaks JSON-RPC `initialize` and
`tools/list` over stdio, then calls `tools/call` for `goal_manage(action="create")`
with a valid HMAC envelope. Asserts the goal lands in the temp DB.

Validates: Requirement 5.1, 5.3, 5.4, 6.2, 6.3, 13.3
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

# The MCP secret used for both signing envelopes and the subprocess env.
TEST_SECRET = "integration-test-secret-32bytes!"
TEST_USER_ID = 1


@pytest.fixture
def seeded_db(tmp_path):
    """Create a temp SQLite DB with Alembic migrations applied and a test user.

    Returns the path to the DB file. The subprocess will connect to this same
    file via ARTH_DB_PATH.
    """
    db_path = tmp_path / "integration_test.db"
    db_url = f"sqlite:///{db_path}"

    # Point the storage layer at the temp DB
    os.environ["DATABASE_URL"] = db_url

    from finagent.storage.database import reset_engine, init_db
    reset_engine()
    init_db()

    # Seed a test user (id=1)
    from finagent.storage import get_or_create_user, set_user_access_status
    uid = get_or_create_user("integration-google-id", "integration@test.local", "Integration User")
    set_user_access_status(uid, "active")

    yield db_path

    # Cleanup: reset engine so other tests aren't affected
    reset_engine()
    del os.environ["DATABASE_URL"]


@pytest.fixture
def mcp_subprocess(seeded_db):
    """Start the MCP server as a subprocess pointing at the seeded DB.

    Yields the subprocess handle. Terminates on fixture teardown.
    """
    env = os.environ.copy()
    env["ARTH_MCP_SECRET"] = TEST_SECRET
    env["ARTH_DB_PATH"] = str(seeded_db)
    # Suppress noisy logs from polluting test output
    env["ARTH_MCP_LOG_LEVEL"] = "WARNING"

    # The cwd must be the src/ directory so imports resolve correctly
    src_dir = str(Path(__file__).parent.parent.parent)

    proc = subprocess.Popen(
        [sys.executable, "-m", "finagent.mcp_server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        cwd=src_dir,
    )

    # Give the server a moment to initialize
    time.sleep(0.5)

    # Verify it hasn't crashed on startup
    assert proc.poll() is None, (
        f"MCP server exited immediately with code {proc.returncode}. "
        f"stderr: {proc.stderr.read().decode()[:500]}"
    )

    yield proc

    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def _send_jsonrpc(proc, msg: dict, timeout: float = 10.0) -> dict | None:
    """Send a JSON-RPC message over stdin and read the response from stdout.

    For notifications (no 'id' field), returns None.
    For requests (with 'id'), reads one line from stdout and parses as JSON.
    """
    line = json.dumps(msg) + "\n"
    proc.stdin.write(line.encode())
    proc.stdin.flush()

    if "id" not in msg:
        # Notification — no response expected
        return None

    # Read response with a timeout
    import select
    ready, _, _ = select.select([proc.stdout], [], [], timeout)
    if not ready:
        raise TimeoutError(f"No response from MCP server within {timeout}s for message id={msg['id']}")

    response_line = proc.stdout.readline().decode().strip()
    if not response_line:
        stderr_output = proc.stderr.read().decode()[:500] if proc.stderr else ""
        raise RuntimeError(f"Empty response from MCP server. stderr: {stderr_output}")

    return json.loads(response_line)


def _make_envelope(user_id: int = TEST_USER_ID, conversation_id: int = 1) -> dict:
    """Create a valid HMAC envelope for the test user."""
    from finagent.agent.hmac_envelope import make_envelope
    secret = TEST_SECRET.encode("utf-8")
    return make_envelope(secret, user_id, conversation_id)


class TestMCPIntegration:
    """Integration test: full MCP server lifecycle over stdio."""

    def test_boot_initialize_tools_list_tool_call_db_write(self, mcp_subprocess, seeded_db):
        """End-to-end: boot → initialize → tools/list → goal_manage create → verify DB."""
        proc = mcp_subprocess

        # --- Step 1: Initialize handshake ---
        resp = _send_jsonrpc(proc, {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "integration-test", "version": "1.0.0"},
            },
        })
        assert resp is not None
        assert "result" in resp, f"Expected 'result' in initialize response, got: {resp}"
        assert "serverInfo" in resp["result"]
        assert resp["result"]["serverInfo"]["name"] == "arth-tools"

        # --- Step 2: Send initialized notification ---
        _send_jsonrpc(proc, {
            "jsonrpc": "2.0",
            "method": "notifications/initialized",
            "params": {},
        })

        # --- Step 3: tools/list — verify all four tools are registered ---
        resp = _send_jsonrpc(proc, {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/list",
            "params": {},
        })
        assert resp is not None
        assert "result" in resp, f"Expected 'result' in tools/list response, got: {resp}"
        tools = resp["result"].get("tools", [])
        tool_names = sorted(t["name"] for t in tools)

        # All four production tools must be present (Requirement 5.1, 13.3)
        expected_tools = ["goal_manage", "insurance_search", "mf_analyze", "profile_collect"]
        for expected in expected_tools:
            assert expected in tool_names, (
                f"Expected '{expected}' in registered tools, got: {tool_names}"
            )

        # --- Step 4: tools/call — create a goal via goal_manage ---
        envelope = _make_envelope(user_id=TEST_USER_ID, conversation_id=1)

        resp = _send_jsonrpc(proc, {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "goal_manage",
                "arguments": {
                    "envelope": envelope,
                    "user_id": TEST_USER_ID,
                    "action": "create",
                    "goal_name": "Integration Test Goal",
                    "target_amount": 1000000,
                    "target_date": "2030-06-15",
                },
            },
        })
        assert resp is not None
        assert "result" in resp, f"Expected 'result' in tools/call response, got: {resp}"

        # The MCP response wraps tool output in content array
        content = resp["result"].get("content", [])
        assert len(content) > 0, f"Expected content in tool response, got: {resp['result']}"

        # Parse the tool's JSON response from the text content
        tool_output_text = content[0].get("text", "")
        tool_output = json.loads(tool_output_text)

        # Verify the tool returned success (Requirement 5.3, 5.4)
        assert "error" not in tool_output or tool_output.get("error") is False, (
            f"Tool returned error: {tool_output}"
        )
        assert "agent_summary" in tool_output, (
            f"Expected 'agent_summary' in tool output, got keys: {list(tool_output.keys())}"
        )
        assert "Integration Test Goal" in tool_output["agent_summary"]
        assert tool_output.get("ui_component") == "goal_card"
        assert tool_output["ui_data"]["target_amount"] == 1000000

        # --- Step 5: Verify the goal landed in the temp DB ---
        # Connect to the same DB file the subprocess used
        from finagent.storage.database import reset_engine, get_session
        from finagent.storage.models import Goal as GoalModel
        from sqlalchemy import select

        os.environ["DATABASE_URL"] = f"sqlite:///{seeded_db}"
        reset_engine()

        with get_session() as session:
            goals = session.execute(
                select(GoalModel).where(GoalModel.user_id == TEST_USER_ID)
            ).scalars().all()

        assert len(goals) == 1, f"Expected 1 goal in DB, found {len(goals)}"
        goal = goals[0]
        assert goal.name == "Integration Test Goal"
        assert goal.target_amount == 1000000
        assert goal.target_date == "2030-06-15"
        assert goal.user_id == TEST_USER_ID

        # Cleanup
        reset_engine()

    def test_tool_call_with_invalid_envelope_rejected(self, mcp_subprocess, seeded_db):
        """tools/call with an invalid HMAC envelope returns an auth error (Req 6.2, 6.3)."""
        proc = mcp_subprocess

        # Initialize handshake
        _send_jsonrpc(proc, {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "integration-test", "version": "1.0.0"},
            },
        })
        _send_jsonrpc(proc, {
            "jsonrpc": "2.0",
            "method": "notifications/initialized",
            "params": {},
        })

        # Craft an envelope signed with the WRONG secret
        from finagent.agent.hmac_envelope import make_envelope
        wrong_secret = b"wrong-secret-definitely-not-right"
        bad_envelope = make_envelope(wrong_secret, TEST_USER_ID, 1)

        resp = _send_jsonrpc(proc, {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "goal_manage",
                "arguments": {
                    "envelope": bad_envelope,
                    "user_id": TEST_USER_ID,
                    "action": "create",
                    "goal_name": "Should Not Exist",
                    "target_amount": 999999,
                    "target_date": "2030-01-01",
                },
            },
        })
        assert resp is not None
        assert "result" in resp, f"Expected 'result' in response, got: {resp}"

        content = resp["result"].get("content", [])
        assert len(content) > 0
        tool_output = json.loads(content[0].get("text", "{}"))

        # Should be an auth error (Requirement 6.3)
        assert tool_output.get("error") is True
        assert tool_output.get("error_type") == "auth_error"

        # Verify nothing was written to the DB
        from finagent.storage.database import reset_engine, get_session
        from finagent.storage.models import Goal as GoalModel
        from sqlalchemy import select

        os.environ["DATABASE_URL"] = f"sqlite:///{seeded_db}"
        reset_engine()

        with get_session() as session:
            goals = session.execute(
                select(GoalModel).where(GoalModel.user_id == TEST_USER_ID)
            ).scalars().all()

        assert len(goals) == 0, f"Expected 0 goals after auth rejection, found {len(goals)}"
        reset_engine()
