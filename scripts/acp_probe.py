#!/usr/bin/env python3
"""Probe kiro-cli ACP — capture all messages on the wire for a tool-using prompt."""
import asyncio
import json
import os
import sys


async def read_messages(stream, label, sink):
    """Read newline-delimited JSON-RPC messages from a stream."""
    while True:
        line = await stream.readline()
        if not line:
            return
        line = line.decode("utf-8", errors="replace").rstrip("\n")
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
            sink.append(msg)
            print(f"[{label}] {json.dumps(msg)[:500]}", flush=True)
        except json.JSONDecodeError:
            print(f"[{label} non-json] {line[:200]}", flush=True)


async def write_message(stdin, msg):
    line = (json.dumps(msg) + "\n").encode("utf-8")
    stdin.write(line)
    await stdin.drain()
    print(f"[client>] {json.dumps(msg)[:300]}", flush=True)


async def main():
    proc = await asyncio.create_subprocess_exec(
        "kiro-cli", "acp", "--agent", "arth-probe", "--trust-all-tools",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    received = []
    stderr_lines = []

    async def drain_stderr():
        while True:
            line = await proc.stderr.readline()
            if not line:
                return
            stderr_lines.append(line.decode("utf-8", errors="replace").rstrip("\n"))

    reader_task = asyncio.create_task(read_messages(proc.stdout, "agent", received))
    stderr_task = asyncio.create_task(drain_stderr())

    await write_message(proc.stdin, {
        "jsonrpc": "2.0", "id": 0, "method": "initialize",
        "params": {
            "protocolVersion": 1,
            "clientCapabilities": {
                "fs": {"readTextFile": True, "writeTextFile": True},
                "terminal": True,
            },
            "clientInfo": {"name": "acp-probe", "version": "0.1.0"},
        },
    })
    await asyncio.sleep(2)

    await write_message(proc.stdin, {
        "jsonrpc": "2.0", "id": 1, "method": "session/new",
        "params": {"cwd": os.getcwd(), "mcpServers": []},
    })

    # Wait up to 45s for session/new response (MCP servers can be slow to init)
    session_id = None
    deadline = asyncio.get_event_loop().time() + 45
    while asyncio.get_event_loop().time() < deadline:
        for m in received:
            if m.get("id") == 1 and "result" in m:
                session_id = m["result"].get("sessionId")
                break
        if session_id:
            break
        await asyncio.sleep(0.3)
    print(f"\n[probe] sessionId={session_id}\n", flush=True)
    if not session_id:
        print("[probe] FAILED to get sessionId, aborting")
        proc.terminate()
        return

    await write_message(proc.stdin, {
        "jsonrpc": "2.0", "id": 2, "method": "session/prompt",
        "params": {
            "sessionId": session_id,
            "prompt": [{
                "type": "text",
                "text": "Calculate 47 squared using a shell tool, then report the result.",
            }],
        },
    })

    start = asyncio.get_event_loop().time()
    while asyncio.get_event_loop().time() - start < 60:
        await asyncio.sleep(0.5)
        # Stop if process exited
        if proc.returncode is not None:
            break
        done = False
        for m in received:
            if m.get("id") == 2 and ("result" in m or "error" in m):
                done = True
                break
            params = m.get("params") or {}
            update = params.get("update") or {}
            kind = update.get("sessionUpdate")
            if kind in ("turn_end", "turn-end", "TurnEnd"):
                done = True
                break
        if done:
            break

    await asyncio.sleep(1)
    if proc.returncode is None:
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), timeout=5)
        except (asyncio.TimeoutError, ProcessLookupError):
            try:
                proc.kill()
            except ProcessLookupError:
                pass

    reader_task.cancel()
    stderr_task.cancel()

    print("\n=== SUMMARY ===")
    print(f"messages received: {len(received)}")
    method_counts = {}
    notif_kinds = {}
    for m in received:
        method = m.get("method") or ("response" if "result" in m or "error" in m else "?")
        method_counts[method] = method_counts.get(method, 0) + 1
        if method in ("session/update", "session/notification"):
            kind = ((m.get("params") or {}).get("update") or {}).get("sessionUpdate", "?")
            notif_kinds[kind] = notif_kinds.get(kind, 0) + 1
    for k, v in method_counts.items():
        print(f"  {k}: {v}")
    if notif_kinds:
        print("  notification kinds:")
        for k, v in notif_kinds.items():
            print(f"    {k}: {v}")
    print(f"\nstderr lines: {len(stderr_lines)}")
    for line in stderr_lines[:8]:
        print(f"  {line[:200]}")

    out_path = os.path.expanduser("~/acp_probe_received.json")
    with open(out_path, "w") as f:
        json.dump(received, f, indent=2)
    print(f"\nFull dump → {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
