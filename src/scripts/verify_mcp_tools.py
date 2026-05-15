#!/usr/bin/env python3
"""Verify that `python -m finagent.mcp_server` advertises exactly the four
expected MCP tools on `tools/list`.

This script:
1. Spawns the MCP server as a subprocess on stdio.
2. Sends the JSON-RPC `initialize` handshake (newline-delimited JSON).
3. Sends `tools/list` and asserts exactly four tools are registered.
4. Validates each tool has `envelope` and `user_id` in its input schema.
5. Prints a summary and exits 0 on success, 1 on failure.

Usage:
    cd src
    .venv/bin/python scripts/verify_mcp_tools.py
"""

import json
import os
import subprocess
import sys
import time

EXPECTED_TOOLS = {"goal_manage", "profile_collect", "mf_analyze", "insurance_search"}

# Ensure required env vars are set for the MCP server to boot
os.environ.setdefault("ARTH_MCP_SECRET", "test-secret-at-least-16-bytes-long")
os.environ.setdefault("ARTH_DB_PATH", ":memory:")


def send_and_receive(proc, request: dict) -> dict:
    """Send a JSON-RPC request (newline-delimited) and read the response line."""
    payload = json.dumps(request) + "\n"
    proc.stdin.write(payload.encode())
    proc.stdin.flush()

    # Read response line (the server writes one JSON line per message)
    line = proc.stdout.readline().decode().strip()
    if not line:
        raise RuntimeError("Empty response from MCP server")
    return json.loads(line)


def send_notification(proc, method: str, params: dict | None = None):
    """Send a JSON-RPC notification (no id, no response expected)."""
    notif = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        notif["params"] = params
    payload = json.dumps(notif) + "\n"
    proc.stdin.write(payload.encode())
    proc.stdin.flush()


def main():
    print("=" * 60)
    print("MCP Server Tool Verification")
    print("=" * 60)

    # Determine the python executable from the venv
    script_dir = os.path.dirname(os.path.abspath(__file__))
    src_dir = os.path.dirname(script_dir)
    python = os.path.join(src_dir, ".venv", "bin", "python3.11")
    if not os.path.exists(python):
        python = os.path.join(src_dir, ".venv", "bin", "python")

    # Spawn the MCP server
    proc = subprocess.Popen(
        [python, "-m", "finagent.mcp_server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=src_dir,
        env={**os.environ, "ARTH_MCP_LOG_LEVEL": "WARNING"},
    )

    try:
        # Brief pause for server to start
        time.sleep(1)

        # Check if process is still alive
        if proc.poll() is not None:
            stderr = proc.stderr.read().decode()
            print(f"  ✗ Server exited immediately with code {proc.returncode}")
            print(f"  stderr: {stderr[:500]}")
            return 1

        # Step 1: Initialize handshake
        print("\n[1] Sending initialize request...")
        resp = send_and_receive(proc, {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "verify_mcp_tools", "version": "1.0.0"},
            },
        })

        if "error" in resp:
            print(f"  ✗ Initialize failed: {resp['error']}")
            return 1

        server_info = resp.get("result", {}).get("serverInfo", {})
        print(f"  ✓ Server: {server_info.get('name', 'unknown')} v{server_info.get('version', '?')}")

        # Send initialized notification
        send_notification(proc, "notifications/initialized")
        time.sleep(0.3)

        # Step 2: List tools
        print("\n[2] Sending tools/list request...")
        resp = send_and_receive(proc, {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/list",
            "params": {},
        })

        if "error" in resp:
            print(f"  ✗ tools/list failed: {resp['error']}")
            return 1

        tools = resp.get("result", {}).get("tools", [])
        tool_names = {t["name"] for t in tools}

        print(f"  Found {len(tools)} tool(s): {sorted(tool_names)}")

        # Step 3: Validate tool count
        print(f"\n[3] Validating tool count...")
        if tool_names != EXPECTED_TOOLS:
            missing = EXPECTED_TOOLS - tool_names
            extra = tool_names - EXPECTED_TOOLS
            if missing:
                print(f"  ✗ Missing tools: {missing}")
            if extra:
                print(f"  ✗ Unexpected tools: {extra}")
            return 1
        print(f"  ✓ Exactly {len(EXPECTED_TOOLS)} tools registered as expected")

        # Step 4: Validate each tool has envelope and user_id in schema
        print(f"\n[4] Validating tool schemas (envelope + user_id args)...")
        all_valid = True
        for tool in sorted(tools, key=lambda t: t["name"]):
            name = tool["name"]
            schema = tool.get("inputSchema", {})
            properties = schema.get("properties", {})
            has_envelope = "envelope" in properties
            has_user_id = "user_id" in properties

            status_parts = []
            if has_envelope:
                status_parts.append("envelope ✓")
            else:
                status_parts.append("envelope ✗")
                all_valid = False
            if has_user_id:
                status_parts.append("user_id ✓")
            else:
                status_parts.append("user_id ✗")
                all_valid = False

            # Check description exists and is meaningful
            desc = tool.get("description", "")
            desc_ok = len(desc) > 50
            if desc_ok:
                status_parts.append(f"description ({len(desc)} chars) ✓")
            else:
                status_parts.append(f"description ({len(desc)} chars) ✗")
                all_valid = False

            symbol = "✓" if (has_envelope and has_user_id and desc_ok) else "✗"
            print(f"  {symbol} {name}: {', '.join(status_parts)}")

        if not all_valid:
            print("\n  ✗ Some tools are missing required args or descriptions")
            return 1

        print(f"\n  ✓ All tools have envelope, user_id, and meaningful descriptions")

        # Step 5: Summary
        print("\n" + "=" * 60)
        print("RESULT: ✓ ALL CHECKS PASSED")
        print("=" * 60)
        print(f"\nThe MCP server advertises exactly {len(EXPECTED_TOOLS)} tools:")
        for tool in sorted(tools, key=lambda t: t["name"]):
            print(f"  • {tool['name']}")
        print("\nEach tool includes `envelope: dict` and `user_id: int` arguments")
        print("for HMAC authentication at the boundary.")
        return 0

    except Exception as exc:
        print(f"\n  ✗ Error: {exc}")
        import traceback
        traceback.print_exc()
        return 1

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    sys.exit(main())
