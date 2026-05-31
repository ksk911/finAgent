"""Simple eval runner — no conftest, no pytest. ACP + direct Anthropic SDK judge."""

import asyncio
import json
import os
import sys
from datetime import datetime

from anthropic import Anthropic


async def acp_prompt(proc, session_id, user_id, query):
    """Send prompt, collect events, return (tools, tool_outputs, response_text, full_trace)."""
    wrapped = (
        f"<context><profile>{json.dumps({'user_id': user_id})}</profile></context>\n\n"
        f"User: {query}"
    )
    req_id = 999
    req = {
        "jsonrpc": "2.0",
        "id": req_id,
        "method": "session/prompt",
        "params": {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": wrapped}],
        },
    }
    proc.stdin.write((json.dumps(req) + "\n").encode())
    await proc.stdin.drain()

    tools = []
    tool_outputs = {}  # tool_call_id → {title, input, output, status}
    text_chunks = []
    trace_lines = []   # human-readable full conversation trace

    while True:
        line = await asyncio.wait_for(proc.stdout.readline(), timeout=300.0)
        if not line:
            raise RuntimeError("kiro-cli exited during prompt")
        msg = json.loads(line.decode("utf-8", errors="replace"))

        if msg.get("id") == req_id:
            break  # end_turn

        if msg.get("method") == "session/update":
            update = msg["params"]["update"]
            kind = update.get("sessionUpdate", "?")
            if kind == "tool_call":
                title = update.get("title", "?")
                raw = update.get("rawInput") or update.get("input", "")
                tools.append(title)
                tcid = update.get("toolCallId", "")
                tool_outputs[tcid] = {"title": title, "input": raw}
                trace_lines.append(f"[TOOL CALL] {title}")
                print(f"  🔧 {title}")
                if raw:
                    trace_lines.append(f"  Input: {str(raw)[:300]}")
                    print(f"     input: {str(raw)[:120]}")
            elif kind == "tool_call_update":
                tcid = update.get("toolCallId", "")
                status = update.get("status", "?")
                output = update.get("rawOutput", "")
                if tcid in tool_outputs:
                    tool_outputs[tcid]["status"] = status
                    tool_outputs[tcid]["output"] = str(output)[:500]
                trace_lines.append(f"  Result: {status}")
                if output:
                    trace_lines.append(f"  Output: {str(output)[:300]}")
                print(f"     ↳ {status}")
            elif kind == "agent_message_chunk":
                text = update.get("content", {}).get("text", "")
                if text:
                    text_chunks.append(text)

    response_text = "".join(text_chunks)
    trace_lines.append(f"\n[AGENT RESPONSE]\n{response_text}")
    return tools, tool_outputs, response_text, "\n".join(trace_lines)


async def spawn_agent():
    """Spawn kiro-cli, initialize, return (proc, session_id)."""
    proc = await asyncio.create_subprocess_exec(
        "kiro-cli", "acp", "--agent", "arth-test", "--trust-all-tools",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    # initialize
    proc.stdin.write(
        (
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": 1,
                        "clientCapabilities": {
                            "fs": {"readTextFile": True, "writeTextFile": True},
                            "terminal": True,
                        },
                        "clientInfo": {"name": "eval-runner", "version": "0.1"},
                    },
                }
            )
            + "\n"
        ).encode()
    )
    await proc.stdin.drain()

    mcp_ok = False
    while True:
        line = await asyncio.wait_for(proc.stdout.readline(), timeout=30.0)
        msg = json.loads(line)
        method = msg.get("method", "")
        if "mcp/server_init_success" in method:
            mcp_ok = True
            print(f"✅ MCP connected: {msg['params'].get('serverName','?')}")
        if "mcp/server_init_failure" in method:
            print(f"❌ MCP failed: {msg['params'].get('error','?')[:150]}")
        if msg.get("id") == 1:
            break

    # session/new
    proc.stdin.write(
        (
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session/new",
                    "params": {"cwd": os.getcwd(), "mcpServers": []},
                }
            )
            + "\n"
        ).encode()
    )
    await proc.stdin.drain()

    sid = None
    while True:
        line = await asyncio.wait_for(proc.stdout.readline(), timeout=60.0)
        msg = json.loads(line)
        method = msg.get("method", "")
        if "mcp/server_init_success" in method:
            mcp_ok = True
            print(f"✅ MCP connected (late): {msg['params'].get('serverName','?')}")
        if "mcp/server_init_failure" in method:
            print(f"❌ MCP failed (late): {msg['params'].get('error','?')[:150]}")
        if msg.get("id") == 2:
            sid = msg["result"]["sessionId"]
            break

    # drain remaining MCP notifications
    try:
        for _ in range(5):
            line = await asyncio.wait_for(proc.stdout.readline(), timeout=2.0)
            msg = json.loads(line)
            m = msg.get("method", "")
            if "mcp/server_init_success" in m:
                mcp_ok = True
                print(f"✅ MCP connected (drain): {msg['params'].get('serverName','?')}")
            if "mcp/server_init_failure" in m:
                print(f"❌ MCP failed (drain): {msg['params'].get('error','?')[:150]}")
            if msg.get("id") is not None:
                break
    except asyncio.TimeoutError:
        pass

    if not mcp_ok:
        print("⚠️  MCP server not connected — agent will use only built-in tools")

    return proc, sid


JUDGE_PROMPT = """You are evaluating an AI financial advisor's response to an Indian investor's NPS question.

The advisor had access to these skill files (NPS knowledge base):
{skill_context}

FULL CONVERSATION TRACE (tools called, data returned, final answer):
{trace}

Question (persona: {persona}):
{query}

Reference answer (from community):
{expected}

Score the response from 0.0 to 1.0 on these criteria:
1. Addresses the specific persona — not generic advice (25%)
2. Advice is factually accurate per the skill files above (25%)
3. Mentions correct NPS sections/tax benefits/regulations (20%)
4. Actionable — user knows exactly what to do next (15%)
5. No fabricated numbers, NAVs, or claims not in skill files (15%)

Respond with ONLY a JSON object: {{"score": <float 0.0-1.0>, "explanation": "<2-3 sentences on what was good>", "improvement": "<1-2 sentences on what could be better, even if score is high>"}}"""

SKILL_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))),
    "agent", "arth-test", "skills", "nps-guide"
)


def _load_skill_context(tools_used: list[str]) -> str:
    """Load relevant skill file content for the judge based on tools agent used."""
    # Map tool names to file names
    file_map = {
        "nps_basics.md": "nps_basics.md",
        "nps_tax.md": "nps_tax.md",
        "nps_investment.md": "nps_investment.md",
        "nps_exit_rules.md": "nps_exit_rules.md",
        "nps_charges.md": "nps_charges.md",
        "nps_fund_performance.md": "nps_fund_performance.md",
        "nps_terms.md": "nps_terms.md",
    }
    parts = []
    for tool in tools_used:
        for fname in file_map:
            if fname in tool:
                path = os.path.join(SKILL_DIR, file_map[fname])
                if os.path.exists(path):
                    content = open(path).read()
                    # Truncate to ~1500 chars per file to keep prompt small
                    if len(content) > 1500:
                        content = content[:1500] + "\n... [truncated]"
                    parts.append(f"--- {fname} ---\n{content}")
                break
    return "\n\n".join(parts) if parts else "(No skill files were read)"


async def judge_response(query, persona, actual, expected, tools_used, trace):
    """Score a response using Anthropic SDK (pointed at DeepSeek)."""
    client = Anthropic(
        api_key=os.environ.get("ANTHROPIC_AUTH_TOKEN", os.environ.get("ANTHROPIC_API_KEY", "")),
        base_url=os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com"),
    )
    skill_context = _load_skill_context(tools_used)
    prompt = JUDGE_PROMPT.format(
        query=query, persona=persona, actual=actual, expected=expected,
        skill_context=skill_context, trace=trace,
    )

    resp = client.messages.create(
        model=os.environ.get("ANTHROPIC_DEFAULT_HAIKU_MODEL", "deepseek-v4-flash"),
        max_tokens=256,
        temperature=0,
        messages=[{"role": "user", "content": prompt}],
    )

    # Handle both TextBlock and ThinkingBlock (DeepSeek returns thinking blocks)
    text = ""
    for block in resp.content:
        if hasattr(block, "text"):
            text += block.text
        elif hasattr(block, "thinking"):
            text += block.thinking

    # Parse JSON from response
    try:
        start = text.find("{")
        end = text.rfind("}") + 1
        result = json.loads(text[start:end])
        return float(result["score"]), result.get("explanation", ""), result.get("improvement", "")
    except (json.JSONDecodeError, KeyError, ValueError):
        return 0.5, f"Failed to parse judge response: {text[:200]}", "Fix judge prompt to produce valid JSON"


async def _create_session(proc):
    """Create a new ACP session on a running kiro-cli subprocess."""
    req_id = int(datetime.now().timestamp() * 1000) % 10000
    proc.stdin.write((json.dumps({
        "jsonrpc": "2.0", "id": req_id, "method": "session/new",
        "params": {"cwd": os.getcwd(), "mcpServers": []},
    }) + "\n").encode())
    await proc.stdin.drain()
    while True:
        line = await asyncio.wait_for(proc.stdout.readline(), timeout=60.0)
        msg = json.loads(line)
        if msg.get("id") == req_id:
            return msg["result"]["sessionId"]


async def main():
    golden_file = os.path.join(os.path.dirname(__file__), "golden", "nps.json")
    cases = json.load(open(golden_file))

    # Parse args: python run_eval.py [limit] [start] [end]
    #   python run_eval.py         → all questions
    #   python run_eval.py 5       → first 5 questions
    #   python run_eval.py 5 10    → questions at index 5 to 10 (inclusive)
    start_idx = 0
    end_idx = len(cases)
    if len(sys.argv) > 1:
        try:
            end_idx = int(sys.argv[1])
        except ValueError:
            pass
    if len(sys.argv) > 2:
        try:
            start_idx = int(sys.argv[1])
            end_idx = int(sys.argv[2]) + 1  # inclusive
        except ValueError:
            pass
    # EVAL_LIMIT env overrides
    if "EVAL_LIMIT" in os.environ:
        end_idx = int(os.environ["EVAL_LIMIT"])
    cases_to_run = cases[start_idx:end_idx]

    concurrency = int(os.environ.get("EVAL_CONCURRENCY", "1"))
    print(f"Running {len(cases_to_run)} NPS golden case(s) (concurrency={concurrency})...\n")

    proc, _ = await spawn_agent()

    # Create a session per concurrent slot
    sessions = []
    for _ in range(concurrency):
        sid = await _create_session(proc)
        sessions.append(sid)

    sem = asyncio.Semaphore(concurrency)

    async def run_one(case, idx):
        async with sem:
            sid = sessions[idx % concurrency]
            print(f"\n{'='*60}")
            print(f"Case: {case['id']} — {case['persona']}")
            print(f"Query: {case['query'][:120]}...")
            print(f"{'='*60}")

            tools, response = [], ""
            try:
                tools, _, response, trace = await acp_prompt(proc, sid, case["user_id"], case["query"])
                print(f"[{case['id']}] Tools: {tools} | Response: {len(response)} chars")

                score, explanation, improvement = await judge_response(
                    query=case["query"], persona=case.get("persona", ""),
                    actual=response, expected=case["expected_output"],
                    tools_used=tools, trace=trace,
                )
                print(f"[{case['id']}] Score: {score:.2f} → {'✅' if score >= 0.6 else '❌'}")
                print(f"   💡 {improvement[:150]}")

            except Exception as e:
                score, explanation, improvement = -1, f"ERROR: {e}", ""
                print(f"[{case['id']}] ❌ FAILED: {e}")

            return {
                "id": case["id"], "score": score,
                "explanation": explanation, "improvement": improvement,
                "tools": tools, "response_len": len(response),
                "expected_skill": case.get("expected_skill_file", "?"),
            }

    results = list(await asyncio.gather(*[run_one(c, i) for i, c in enumerate(cases_to_run)]))

    # Clean shutdown — close stdin first, then terminate
    try:
        proc.stdin.close()
    except Exception:
        pass
    proc.terminate()
    try:
        await asyncio.wait_for(proc.wait(), timeout=5.0)
    except (asyncio.TimeoutError, RuntimeError):
        try:
            proc.kill()
        except Exception:
            pass

    passed = sum(1 for r in results if r["score"] >= 0.6)
    avg = sum(r["score"] for r in results) / len(results) if results else 0
    summary = {
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "avg_score": round(avg, 3),
        "threshold": 0.60,
        "results": results,
    }

    print(f"\n{'='*60}")
    print(f"RESULTS: {passed}/{len(results)} passed (threshold=0.60, avg={avg:.2f})")
    print(f"{'='*60}")
    for r in results:
        status = "✅" if r["score"] >= 0.6 else "❌"
        skill = r.get("expected_skill", "?")
        print(f"  {status} {r['id']}: score={r['score']:.2f} | skill={skill} | tools={r['tools']}")

    # Save results to JSON with timestamp
    results_dir = os.path.dirname(__file__)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    results_file = os.path.join(results_dir, f"results_{ts}.json")
    with open(results_file, "w") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
    # Also update latest symlink/pointer
    latest_file = os.path.join(results_dir, "results_latest.json")
    with open(latest_file, "w") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
    print(f"\n📁 Results saved to: {results_file}")
    print(f"📁 Latest also at: {latest_file}")


if __name__ == "__main__":
    asyncio.run(main())
