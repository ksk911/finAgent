"""Eval harness conftest — kiro-cli ACP session fixtures and helpers."""

import asyncio
import json
import os
from pathlib import Path

import pytest

GOLDEN_DIR = Path(__file__).parent / "golden"

# ── ACP JSON-RPC helpers ──────────────────────────────────────────────


def _next_id():
    """Simple incrementing id counter."""
    _next_id._counter += 1
    return _next_id._counter


_next_id._counter = 0


async def _send_request(proc, method, params):
    """Send a JSON-RPC request and write to stdin."""
    req = {"jsonrpc": "2.0", "id": _next_id(), "method": method, "params": params}
    data = (json.dumps(req) + "\n").encode("utf-8")
    proc.stdin.write(data)
    await proc.stdin.drain()


async def _read_response(proc, timeout=60.0):
    """Read lines from stdout until we get a response matching our request id."""
    while True:
        line = await asyncio.wait_for(proc.stdout.readline(), timeout=timeout)
        if not line:
            raise RuntimeError("kiro-cli subprocess exited unexpectedly")
        msg = json.loads(line.decode("utf-8", errors="replace"))
        if "result" in msg or "error" in msg:
            return msg


async def _acp_initialize(proc):
    """Send initialize + session/new, return session_id."""
    await _send_request(
        proc,
        "initialize",
        {
            "protocolVersion": 1,
            "clientCapabilities": {
                "fs": {"readTextFile": True, "writeTextFile": True},
                "terminal": True,
            },
            "clientInfo": {"name": "arth-eval-harness", "version": "0.1.0"},
        },
    )
    init_resp = await _read_response(proc, timeout=30.0)
    if "error" in init_resp:
        raise RuntimeError(f"ACP initialize failed: {init_resp['error']}")

    await _send_request(
        proc, "session/new", {"cwd": os.getcwd(), "mcpServers": []}
    )

    # Read until we get session/new response, but also catch MCP init notifications
    session_id = None
    mcp_ok = False
    while True:
        line = await asyncio.wait_for(proc.stdout.readline(), timeout=60.0)
        if not line:
            raise RuntimeError("kiro-cli exited during session/new")
        msg = json.loads(line.decode("utf-8", errors="replace"))

        method = msg.get("method", "")
        if "mcp/server_init_success" in method:
            mcp_ok = True
        elif "mcp/server_init_failure" in method:
            err = msg.get("params", {}).get("error", "?")
            print(f"[CONFTEST] MCP init FAILED: {err}")

        if msg.get("id") is not None and ("result" in msg or "error" in msg):
            if "error" in msg:
                raise RuntimeError(f"session/new failed: {msg['error']}")
            session_id = msg["result"]["sessionId"]
            break

    if not session_id:
        raise RuntimeError("session/new did not return sessionId")

    # Drain MCP init notifications (they may arrive after session/new response)
    try:
        for _ in range(10):
            line = await asyncio.wait_for(proc.stdout.readline(), timeout=3.0)
            msg = json.loads(line.decode("utf-8", errors="replace"))
            method = msg.get("method", "")
            if "mcp/server_init_success" in method:
                mcp_ok = True
            elif "mcp/server_init_failure" in method:
                err = msg.get("params", {}).get("error", "?")
                print(f"[CONFTEST] MCP init FAILED (post-drain): {err}")
            if msg.get("id") is not None:
                break  # unexpected response, stop draining
    except asyncio.TimeoutError:
        pass  # no more notifications

    if not mcp_ok:
        print("[CONFTEST] WARNING: MCP server did not initialize — agent will have no tools")

    return session_id


# ── Fixtures ──────────────────────────────────────────────────────────


@pytest.fixture
async def acp_session():
    """Spawn kiro-cli ACP subprocess per test.

    Function-scoped (not session) because asyncio_mode=auto creates a new
    event loop per test, and subprocess streams are tied to their loop.
    """
    proc = await asyncio.create_subprocess_exec(
        "kiro-cli",
        "acp",
        "--agent",
        "arth-test",
        "--trust-all-tools",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    try:
        session_id = await _acp_initialize(proc)
    except Exception:
        proc.terminate()
        await proc.wait()
        raise

    yield {"proc": proc, "session_id": session_id}

    proc.terminate()
    try:
        await asyncio.wait_for(proc.wait(), timeout=5.0)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()


# ── Prompt runner ─────────────────────────────────────────────────────


async def run_prompt(proc, session_id, user_id, query):
    """Send a prompt to kiro-cli ACP and collect events until end_turn.

    Returns list of event dicts with keys: kind, data.
    """
    wrapped = (
        f"<context><profile>{json.dumps({'user_id': user_id})}</profile></context>\n\n"
        f"User: {query}"
    )
    req_id = _next_id()
    await _send_request(
        proc,
        "session/prompt",
        {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": wrapped}],
        },
    )

    events = []
    while True:
        line = await asyncio.wait_for(proc.stdout.readline(), timeout=300.0)
        if not line:
            raise RuntimeError("kiro-cli subprocess exited during prompt")
        msg = json.loads(line.decode("utf-8", errors="replace"))

        # Check if this is the final response to our prompt
        msg_id = msg.get("id")
        if msg_id == req_id and ("result" in msg or "error" in msg):
            events.append({"kind": "end_turn", "data": msg.get("result", {})})
            break

        # Handle session/update notifications
        if msg.get("method") == "session/update":
            params = msg.get("params", {})
            update = params.get("update", {})
            session_update_kind = update.get("sessionUpdate", "unknown")
            events.append({"kind": session_update_kind, "data": update})

    return events


# ── Golden loader ─────────────────────────────────────────────────────


def load_golden(category: str) -> list[dict]:
    """Load golden test cases for a category."""
    file = GOLDEN_DIR / f"{category}.json"
    if not file.exists():
        return []
    return json.loads(file.read_text())
