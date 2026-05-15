"""Smoke test: MCP server boots and responds to tools/list."""

import json
import os
import subprocess
import sys
import time

import pytest


@pytest.fixture
def mcp_server_process(tmp_path):
    """Start the MCP server as a subprocess and yield it."""
    db_path = str(tmp_path / "test.db")
    env = os.environ.copy()
    env["ARTH_MCP_SECRET"] = "test-secret-for-verification-1234"
    env["ARTH_DB_PATH"] = db_path

    proc = subprocess.Popen(
        [sys.executable, "-m", "finagent.mcp_server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        cwd=str(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))),
    )
    yield proc
    proc.terminate()
    proc.wait(timeout=5)


def _send_jsonrpc(proc, msg: dict) -> dict | None:
    """Send a JSON-RPC message and read the response (if msg has an id)."""
    line = json.dumps(msg) + "\n"
    proc.stdin.write(line.encode())
    proc.stdin.flush()
    if "id" in msg:
        response_line = proc.stdout.readline().decode().strip()
        return json.loads(response_line)
    return None


def test_mcp_server_boots_and_lists_zero_tools(mcp_server_process):
    """The MCP server starts, handles initialize, and returns registered tools."""
    proc = mcp_server_process

    # 1. Send initialize
    resp = _send_jsonrpc(proc, {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "test-client", "version": "1.0.0"},
        },
    })
    assert resp is not None
    assert "result" in resp, f"Expected result in initialize response, got: {resp}"
    assert "serverInfo" in resp["result"]

    # 2. Send initialized notification
    _send_jsonrpc(proc, {
        "jsonrpc": "2.0",
        "method": "notifications/initialized",
        "params": {},
    })

    # 3. Send tools/list
    resp = _send_jsonrpc(proc, {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/list",
        "params": {},
    })
    assert resp is not None
    assert "result" in resp, f"Expected result in tools/list response, got: {resp}"
    tools = resp["result"].get("tools", [])
    tool_names = sorted(t["name"] for t in tools)
    assert "goal_manage" in tool_names, f"Expected goal_manage in tools, got: {tool_names}"
    assert "profile_collect" in tool_names, f"Expected profile_collect in tools, got: {tool_names}"
    assert "mf_analyze" in tool_names, f"Expected mf_analyze in tools, got: {tool_names}"
