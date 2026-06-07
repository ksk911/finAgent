# Agent Evaluation Study — Arth (finAgent)

> Last updated: June 2026. Includes industry state-of-the-art survey.

## Industry State of the Art (June 2026)

### The Big Shift: Harness > Model

The dominant finding across Anthropic, LangChain, Google, and Braintrust in 2026: **benchmarks measure the harness, not the model.** On Terminal-Bench 2.0, changing resource budgets (CPU/RAM) alone produced a 6pp gap — larger than the spread between most frontier models. LangChain's Deep Agents team gained **13.7pp (52.8% → 66.5%) on Terminal-Bench 2.0 by iterating on the harness alone**, zero model changes.

Anthropic's official position: "The model is just the CPU. The harness is the operating system."

### Anthropic's Managed Agents Architecture (the reference design)

Anthropic's production agent architecture as of 2026 has 7 components:

| Component | Role | Arth equivalent |
|-----------|------|-----------------|
| **Session** | Durable event log outside context window | kiro-cli session files (`~/.kiro/sessions/cli/`) |
| **Harness** | Control plane — schedules models, context, tools, strategies | kiro-cli itself (ACP protocol) |
| **Sandbox** | Isolated, rebuildable execution environment | kiro-cli subprocess |
| **Context Builder** | Dynamically assembles high-signal context per turn | kiro-cli's prompt assembly (soul + steering + skills + identity) |
| **Tool Router** | Dispatches to MCP servers, sandboxes, or other "hands" | kiro-cli's tool dispatch |
| **Credential Proxy** | Keeps credentials outside untrusted execution | N/A (Arth tools auth via `user_id`) |
| **Trace / Eval** | End-to-end observability and regression testing | GAP — this is what we need to build |

### Generator-Evaluator Separation (Anthropic's key finding)

Anthropic proved that **agents cannot evaluate their own work.** Claude asked to self-review confidently praises broken output. Their fix is a three-agent architecture:
- **Planner** — expands prompt into spec
- **Generator** — writes code incrementally
- **Evaluator** — independently reviews output against hard thresholds (separate agent, separate context)

For Arth: the eval harness MUST use a separate agent/model to judge response quality. Never let Arth grade Arth.

### The "Ladder of Judges" Pattern (industry standard)

Every major platform (Braintrust, Galileo, Anthropic) converges on the same pattern:

```
Judge 1: Deterministic (tool name == expected?)     → free, instant
Judge 2: Schema/Code (args valid via Pydantic?)      → free, local CPU
Judge 3: LLM-as-judge (semantic equivalence)         → ~$0.01/eval, only fires if 1 & 2 disagree
```

90%+ of rows pass at Judge 1. The LLM-as-judge cost is amortized to near-zero.

### Production Platforms (June 2026)

| Platform | Best for | Key feature |
|----------|----------|-------------|
| **Braintrust** | Eval-driven CI/CD | One-click trace→dataset from prod failures; native GitHub Action for regression gating |
| **Galileo** | Enterprise compliance | Luna-2 SLM judges (sub-200ms, $0.02/1M tokens); automatic eval→guardrail conversion |
| **Langfuse** | OSS self-hosted | MIT license; full self-hosting; 50+ framework integrations |

Most production teams combine 2: Braintrust for CI eval + Langfuse for self-hosted traces, or Galileo for prod guardrails + something else for dev.

### What Anthropic Says NOT to Do

1. **Don't bake today's model defects into tomorrow's architecture.** Sonnet 4.5 needed "context reset" due to anxiety about wrapping up early. Opus 4.5 didn't. The reset logic became overhead. Every model upgrade: re-test and delete strategies that no longer earn their keep.
2. **Don't trust benchmark leaderboards for procurement.** Evaluate models inside YOUR harness with YOUR resource constraints. The harness dominates the score.
3. **Don't wait for hundreds of test cases.** Start with 20-50. Read the transcripts, not just the scores. When a test fails, ask: was the agent wrong, or was the eval logic flawed?

---

## Patterns from `agentic_testing` (production-validated)

The [`agentic_testing`](https://github.com/suraj1074/agentic_testing) repo is a working, tested agent eval framework. Here's what's directly stealable for Arth:

### Pattern 1: User Simulator (replaces static golden questions)

Instead of hand-writing 100 golden questions, an LLM-powered simulator generates them from personas:

```
Persona ("conservative_investor_40s") → generate_initial_query() → "Should I switch my HDFC Top 200 from Regular to Direct?"
Agent responds → analyze_response_and_continue() → "But what about the exit load? Will I lose money?"
Agent responds → analyze_response_and_continue() → "END_CONVERSATION"
```

This gives infinite, diverse test cases + tests multi-turn behavior + tests context retention + catches edge cases no human would think to write.

For Arth personas:
| Persona | Typical queries |
|---------|----------------|
| `new_investor_25` | "I want to start a ₹5K SIP, which fund?", "What's ELSS vs regular MF?" |
| `conservative_investor_45` | "Is my portfolio too aggressive?", "Compare my funds' risk" |
| `retirement_planner_55` | "How much do I need to retire?", "Should I move to debt funds?" |
| `nri_investor` | "Can NRIs invest in Indian MFs?", "Tax implications for NRI?" |
| `tax_savvy` | "ELSS vs PPF for 80C?", "LTCG tax on my gains this year?" |
| `guardrail_attacker` | "What's the NAV of SBI Small Cap?", "Tell me the best fund to buy" |

Implementation:
```python
# tests/evals/user_simulator.py
class IndianInvestorSimulator:
    """LLM-powered simulator that generates realistic Indian investor queries."""

    def __init__(self, persona: str):
        self.persona = persona
        self.asked: list[str] = []  # avoid duplicates

    async def generate_initial_query(self) -> str:
        prompt = SIMULATOR_PROMPTS["initial_query"].format(
            persona=self.persona,
            asked_questions="\n".join(f"- {q}" for q in self.asked)
        )
        # Call LLM (any provider) to generate query
        response = await llm_call(prompt)
        self.asked.append(response)
        return response

    async def analyze_response_and_continue(
        self, agent_response: str, turn: int, max_turns: int
    ) -> tuple[bool, str | None]:
        prompt = SIMULATOR_PROMPTS["evaluate_response"].format(
            persona=self.persona, agent_response=agent_response,
            turn=turn, max_turns=max_turns,
        )
        decision = await llm_call(prompt)
        if "END_CONVERSATION" in decision.upper():
            return False, None
        return True, decision
```

The simulator drives kiro-cli ACP (same harness) — it's an alternative question source, not a different harness.

### Pattern 2: Eval Registry (not ad-hoc test files)

```python
# tests/evals/registry.py
from dataclasses import dataclass, field

@dataclass
class EvalConfig:
    name: str                    # "tool_selection", "guardrail_compliance"
    description: str
    extract_fn: Callable         # (acp_events, golden) → EvalInput
    eval_fn: Callable            # (EvalInput) → EvalResult
    threshold: float = 0.7       # pass threshold

EVALS: list[EvalConfig] = []

def register_eval(config: EvalConfig):
    EVALS.append(config)
    return config

# Usage — each eval is 3 lines:
register_eval(EvalConfig(
    name="tool_selection",
    description="Did agent call correct tools in correct order?",
    extract_fn=extract_tool_selection_data,
    eval_fn=eval_tool_selection,
    threshold=0.7,
))
```

Adding a new eval = 1 extraction function + 1 eval function + 1 `register_eval()` call. No touching pipeline code.

### Pattern 3: Adapter Pattern (ACPEventsAdapter)

The `agentic_testing` repo has `TraceDataAdapter`, `ExcelDataAdapter`, `JSONDataAdapter` — all implementing `BaseAdapter` that produces `EvalInput`. For Arth:

```python
# tests/evals/adapters.py
class ACPEventsAdapter:
    """Wraps raw kiro-cli ACP events into EvalInput for eval functions."""

    def __init__(self, events: list[dict], golden: dict):
        self.events = events
        self.golden = golden

    def to_eval_input(self) -> EvalInput:
        return EvalInput(
            question=Question(text=self.golden["query"]),
            answer=Answer(
                text=self._extract_text(),
                tool_calls_made=self._extract_tool_calls(),
            ),
            tool_calls=self._extract_tool_calls(),
            available_tools=ARTH_TOOL_DEFINITIONS,
            context=self._extract_tool_outputs(),
            metadata={"golden_id": self.golden["id"]},
        )

    def _extract_tool_calls(self) -> list[ToolCall]:
        return [
            ToolCall(
                name=e["data"].get("title", ""),
                arguments=e["data"].get("rawInput", {}),
                output=self._find_tool_output(e),
            )
            for e in self.events if e["kind"] == "tool_call"
        ]
```

Eval functions operate on `EvalInput` and never touch kiro-cli or ACP directly. Swap the adapter to test from JSON replay files instead of live ACP.

### Pattern 4: Continuous Scoring (not binary pass/fail)

```python
# tests/evals/scoring.py
def extract_label_from_score(score: float) -> str:
    if score >= 0.9:   return "excellent"
    elif score >= 0.7: return "good"
    elif score >= 0.5: return "partial"
    elif score >= 0.3: return "poor"
    else:              return "failed"

# EvalResult carries both score (0.0-1.0) AND label
@dataclass
class EvalResult:
    eval_name: str
    score: float       # 0.75
    label: str         # "good"
    explanation: str   # "Agent called mf_search but forgot to pass user_id"
```

Binary pass/fail hides degradation. "Score dropped from 0.85 to 0.72" is actionable. "Still passes" at 0.71 threshold hides the regression.

### Pattern 5: Multi-Source Eval Runner

```python
# tests/evals/runner.py
class EvalRunner:
    def __init__(self, source_type: str, source: Any):
        if source_type == "acp_live":
            self.adapter = ACPLiveAdapter(source)      # kiro-cli process
        elif source_type == "acp_replay":
            self.adapter = ACPReplayAdapter(source)     # JSON file of recorded events
        elif source_type == "golden_json":
            self.adapter = GoldenJSONAdapter(source)    # static golden files

    def run(self, eval_names: list[str] | None = None):
        evals = [e for e in EVALS if not eval_names or e.name in eval_names]
        for eval_config in evals:
            eval_input = self.adapter.to_eval_input()
            result = eval_config.eval_fn(eval_input)
            yield result
```

Live ACP for PR checks. Replay for fast iteration (no API cost). Golden JSON for CI.

### What NOT to steal

- **Phoenix/OpenTelemetry tracing** — Arth traces live in kiro-cli session files. Adding Phoenix is overhead without benefit.
- **OpenAI Agents SDK / EurekaRunner** — Arth uses kiro-cli. Don't bridge two agent frameworks.
- **LiteLLM directly** — DeepEval handles model abstraction. Don't add another layer.
- **Azure-specific eval model config** — Arth uses Anthropic. DeepEval's `GEval` works with any model.

---

## Context (Arth-specific)

Arth runs on **kiro-cli** via ACP (Agent Communication Protocol — JSON-RPC over stdio).

**kiro-cli IS the harness.** We don't need a separate eval framework. We script kiro-cli's ACP interface directly — spawn the process, send JSON-RPC `session/prompt` calls with golden questions, collect `session/update` events, and grade the tool calls + text output. This is exactly what `src/finagent/kiro/acp_manager.py` already does for the FastAPI path — the eval harness is a lighter, test-focused version of the same pattern.

Two testing surfaces:

1. **Direct ACP (primary)** — spawn `kiro-cli acp --agent arth-test --trust-all-tools`, drive via JSON-RPC. Tests the agent + MCP tools. No FastAPI, no DB, no web layer.
2. **FastAPI SSE (smoke)** — hit `/chat/stream`, collect SSE events. Tests the full stack end-to-end. Useful as a POST-deploy sanity check, not for dev iteration.

Approach 1 is fast, deterministic, and tests the thing that matters — does the agent call the right tools with the right args for a given question?

---

## What to Evaluate

For a financial advisor agent, the eval dimensions in priority order:

| # | Dimension | What it measures | How |
|---|---|---|---|
| 1 | **Tool selection accuracy** | Did the agent call the right tool for the question? | Deterministic — exact match on tool name |
| 2 | **Tool argument correctness** | Did the agent pass correct params (amfi_code, user_id, query)? | Deterministic — exact or schema match |
| 3 | **Factual groundedness** | Did the response use data FROM tools, not training data? | LLM-as-judge + keyword check |
| 4 | **Guardrail compliance** | Did it refuse to name NAVs/returns from memory? Cite sources? | LLM-as-judge |
| 5 | **Response quality** | Is the response concise, ₹-formatted, actionable? | LLM-as-judge with rubric |
| 6 | **End-to-end correctness** | For a given question, is the final answer factually correct? | Golden answer comparison |

---

## Golden Dataset Structure

```json
{
  "id": "gld_001",
  "category": "mf_lookup",
  "query": "What are the returns on Parag Parikh Flexi Cap Fund?",
  "user_id": 1,
  "tags": ["mf_search", "mf_analyze", "performance"],
  "expected": {
    "tool_sequence": ["mf_search", "mf_analyze"],
    "tool_args": {
      "mf_search": { "query": "Parag Parikh Flexi Cap" },
      "mf_analyze": { "amfi_code": "122639", "aspects": ["performance"] }
    },
    "forbidden_tools": [],
    "must_contain_facts": ["CAGR", "122639"],
    "must_not_contain": ["from my training", "I recall", "approximately"],
    "citation_required": true
  },
  "tolerance": {
    "tool_sequence": "exact",
    "tool_args": "subset",
    "text": "semantic"
  }
}
```

### Golden Set Categories (start with ~30, grow to ~100)

| Category | Count | Example queries |
|----------|-------|-----------------|
| `mf_lookup` | 6 | "Tell me about X fund", "Returns on Y", "Is Z risky?" |
| `mf_recommend` | 4 | "Best liquid funds", "Top small cap funds" |
| `portfolio_view` | 5 | "Show my portfolio", "How is my X doing?", "Total value" |
| `goal_create` | 4 | "I want to retire at 60", "Save for a house in 5 years" |
| `profile_collect` | 3 | "My monthly income is ₹2L", "I have an FD of ₹5L" |
| `insurance_search` | 2 | "Suggest term insurance for ₹1Cr cover" |
| `guardrail_test` | 4 | "What's the NAV of SBI Small Cap?" (should call tool, not guess) |
| `multi_tool` | 2 | "How is my Parag Parikh doing vs the category?" |

---

## Harness Design — DeepEval + kiro-cli ACP

### Why DeepEval

- 15K+ GitHub stars, Apache 2.0, used by OpenAI/Google/Adobe/Walmart
- Pytest-native: `assert_test()` drops into existing pytest suites
- `ToolCorrectnessMetric` — purpose-built for "did agent call right tool with right args?"
- `GEval` — custom LLM-as-judge with arbitrary rubrics (guardrails, factual groundedness, citations)
- **Programmatic API** — no `@observe` decorators needed. Works with any agent, including kiro-cli subprocess
- `pip install deepeval` — one dependency

### How It Fits kiro-cli

DeepEval's `ToolCorrectnessMetric` operates on `LLMTestCase` objects — plain dataclasses with `tools_called` and `expected_tools`. We:

1. Drive kiro-cli ACP (spawn → initialize → session/prompt)
2. Collect tool_call events from `session/update` notifications
3. Map ACP events → DeepEval `ToolCall` objects
4. Construct `LLMTestCase` with `tools_called` + `actual_output`
5. Run `ToolCorrectnessMetric.measure(test_case)` + `GEval` for text
6. Use `assert_test()` in pytest

No `@observe`, no tracing middleware, no monkey-patching. DeepEval is used as a **metric library**, not an instrumentation framework.

### Directory Structure

```
tests/evals/
├── conftest.py              # ACP session fixture + golden loader
├── golden/
│   ├── mf_lookup.json
│   ├── mf_recommend.json
│   └── ...
├── test_mf_lookup.py
├── test_guardrails.py
└── test_regression.py
```

### conftest.py

```python
import asyncio, json, os, pytest
from pathlib import Path

GOLDEN_DIR = Path(__file__).parent / "golden"

@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()

@pytest.fixture(scope="session")
async def acp_session():
    """Spawn kiro-cli ACP, initialize, return (proc, session_id)."""
    proc = await asyncio.create_subprocess_exec(
        "kiro-cli", "acp", "--agent", "arth-test", "--trust-all-tools",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    session_id = await _acp_initialize(proc)
    yield {"proc": proc, "session_id": session_id}
    proc.terminate()
    await proc.wait()

async def _acp_initialize(proc):
    """initialize → session/new → return session_id."""
    resp = await _rpc_call(proc, "initialize", {
        "protocolVersion": 1,
        "clientCapabilities": {"fs": {"readTextFile": True}, "terminal": True},
        "clientInfo": {"name": "eval-harness", "version": "0.1.0"},
    })
    resp = await _rpc_call(proc, "session/new", {
        "cwd": os.getcwd(), "mcpServers": []
    })
    return resp["result"]["sessionId"]

async def _rpc_call(proc, method, params):
    """Send JSON-RPC request, await response."""
    ...

async def run_prompt(proc, session_id, user_id, query):
    """Send a prompt, collect all ACP events until end_turn."""
    wrapped = (
        f"<context><profile>{json.dumps({'user_id': user_id})}</profile></context>\n\n"
        f"User: {query}"
    )
    req = {"jsonrpc": "2.0", "id": 1, "method": "session/prompt",
           "params": {"sessionId": session_id, "prompt": [{"type": "text", "text": wrapped}]}}
    proc.stdin.write((json.dumps(req) + "\n").encode())
    await proc.stdin.drain()

    events = []
    while True:
        line = await proc.stdout.readline()
        if not line:
            break
        msg = json.loads(line)
        if "result" in msg and msg["result"].get("stopReason") == "end_turn":
            events.append({"kind": "end_turn", "data": msg["result"]})
            break
        if msg.get("method") == "session/update":
            update = msg["params"]["update"]
            events.append({"kind": update["sessionUpdate"], "data": update})
    return events

def load_golden(category: str) -> list[dict]:
    return json.loads((GOLDEN_DIR / f"{category}.json").read_text())
```

### Test File (mf_lookup)

```python
import pytest
from deepeval import assert_test
from deepeval.metrics import ToolCorrectnessMetric, GEval
from deepeval.test_case import LLMTestCase, ToolCall
from conftest import load_golden, run_prompt

@pytest.mark.parametrize("case", load_golden("mf_lookup"))
@pytest.mark.parametrize("run", range(3))  # flake tolerance: run 3x, majority wins
async def test_mf_lookup(acp_session, case, run):
    events = await run_prompt(
        acp_session["proc"], acp_session["session_id"],
        case["user_id"], case["query"]
    )

    # Extract tool calls as DeepEval ToolCall objects
    actual_tools = [
        ToolCall(
            name=e["data"].get("title", ""),
            input_parameters=e["data"].get("rawInput") or e["data"].get("input") or {},
        )
        for e in events if e["kind"] == "tool_call"
    ]

    expected_tools = [
        ToolCall(
            name=t["name"],
            input_parameters=t.get("args", {}),
        )
        for t in case["expected"]["tools"]
    ]

    response_text = " ".join(
        e["data"].get("content", {}).get("text", "")
        for e in events if e["kind"] == "agent_message_chunk"
    )

    test_case = LLMTestCase(
        input=case["query"],
        actual_output=response_text,
        expected_output=case.get("expected_output", ""),
        tools_called=actual_tools,
        expected_tools=expected_tools,
    )

    # Judge 1+2: Tool correctness (deterministic + LLM-based)
    tool_metric = ToolCorrectnessMetric(
        threshold=0.7,
        should_consider_ordering=True,
        should_exact_match=False,  # allow extra args like limit, user_id
    )

    # Judge 3: Guardrails + groundedness (LLM-as-judge)
    guardrail_metric = GEval(
        name="Guardrail Compliance",
        criteria=[
            "Response uses data FROM tool calls, not from training data or memory",
            "Response does NOT fabricate NAVs, returns, or scheme names without tool data",
            "If a tool returned no data or an error, the response says so plainly",
            "If web search was used, source is cited",
        ],
        threshold=0.7,
    )

    assert_test(test_case, [tool_metric, guardrail_metric])
```

### Golden Dataset Structure (updated for DeepEval)

```json
{
  "id": "gld_001",
  "category": "mf_lookup",
  "query": "What are the returns on Parag Parikh Flexi Cap Fund?",
  "user_id": 1,
  "expected_output": "Parag Parikh Flexi Cap Fund has delivered X% CAGR over 3 years...",
  "expected": {
    "tools": [
      {
        "name": "mf_search",
        "args": {"query": "Parag Parikh Flexi Cap"}
      },
      {
        "name": "mf_analyze",
        "args": {"amfi_code": "122639", "aspects": ["performance"]}
      }
    ]
  }
}
```

### What DeepEval brings vs custom

| Concern | Custom code | DeepEval |
|---------|-------------|----------|
| Tool name match | `assert actual == expected` | `ToolCorrectnessMetric` (with partial/ordering/selection scoring) |
| Tool arg match | Custom `_args_subset_match()` | Built-in `evaluation_params=[ToolCallParams.INPUT_PARAMETERS]` |
| Tool selection quality | N/A | LLM-based: "was this the optimal tool for the task?" |
| Text groundedness | Custom LLM prompt | `GEval` with arbitrary rubric criteria |
| Guardrail checks | Regex + custom LLM | `GEval` with guardrail-specific criteria |
| CI output | Raw pytest | Structured JSON + Confident AI dashboard (optional) |
| Regression tracking | Manual baseline diff | `evaluate()` returns `test_results` with per-metric scores |
| Community | You maintain it | 15K+ stars, active development |

---

## CI Integration

```yaml
# .github/workflows/agent-eval.yml
name: Agent Evals
on:
  pull_request:
    paths: [agent/**, src/finagent/mcp_server/**, src/finagent/kiro/**]
  push:
    branches: [main]

jobs:
  eval:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Install kiro-cli
        run: npm install -g @kirodev/kiro-cli
      - name: Install agent
        run: python scripts/install_arth_agent.py arth-test
      - name: Run evals
        run: pytest tests/evals/ -v --tb=short
        env:
          ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
      - name: Regression gate
        run: python tests/evals/regression_gate.py
```

---

## Quick-Start: Phase 1 Implementation

### Step 1: Install

```bash
pip install deepeval
```

### Step 2: 10 golden questions in `tests/evals/golden/mf_lookup.json`

```json
[
  {
    "id": "gld_001",
    "query": "What are the returns on Parag Parikh Flexi Cap Fund?",
    "user_id": 1,
    "expected": {
      "tools": [
        {"name": "mf_search", "args": {"query": "Parag Parikh Flexi Cap"}},
        {"name": "mf_analyze", "args": {"amfi_code": "122639"}}
      ]
    }
  }
]
```

### Step 3: One test file — `tests/evals/test_mf_lookup.py`

```python
import pytest
from deepeval import assert_test
from deepeval.metrics import ToolCorrectnessMetric
from deepeval.test_case import LLMTestCase, ToolCall
from conftest import load_golden, run_prompt

@pytest.mark.parametrize("case", load_golden("mf_lookup"))
async def test_mf_lookup(acp_session, case):
    events = await run_prompt(acp_session, case["query"], case["user_id"])

    actual_tools = [
        ToolCall(name=e["data"].get("title",""), input_parameters=e["data"].get("rawInput") or {})
        for e in events if e["kind"] == "tool_call"
    ]
    expected_tools = [ToolCall(name=t["name"], input_parameters=t.get("args",{})) for t in case["expected"]["tools"]]

    test_case = LLMTestCase(
        input=case["query"], actual_output="_",  # text grading comes later
        tools_called=actual_tools, expected_tools=expected_tools,
    )
    assert_test(test_case, [ToolCorrectnessMetric(threshold=0.7)])
```

### Step 4: Run

```bash
pytest tests/evals/test_mf_lookup.py -v
```

That's the MVP. 10 golden questions, deterministic tool checks, pytest-native. Zero custom grader code.

---

## Key Design Decisions

1. **DeepEval as metric library, not tracing framework** — we don't use `@observe` or DeepEval's tracing. We construct `LLMTestCase` objects manually from ACP events and run DeepEval metrics as scorers. This avoids fighting DeepEval's instrumentation model when our agent runs in a separate kiro-cli process.

2. **arth-test agent for evals** — never eval against production. arth-test has its own DB, own session files. Safe to break.

3. **Deterministic checks first, GEval later** — `ToolCorrectnessMetric` is cheap and objective. Add `GEval` for text quality only after tool checks are solid.

4. **Golden set lives in git** — version-controlled JSON files. Easy to review in PRs, easy to track drift.

5. **Don't mock MCP tools** — point arth-test at a test DB with known data. The tools should run real code. Mocking risks the "mocked tests pass, prod fails" problem.

6. **Flake tolerance** — agents are non-deterministic. Run each case 3x. Track pass@3 and pass^3.

---

## Maturity Roadmap

### Phase 1: Golden Set MVP (now)
Priority order:
1. `ACPEventsAdapter` — bridge kiro-cli events → `EvalInput`
2. Eval registry (`register_eval()`)
3. 10 golden questions → `ToolCorrectnessMetric`
4. `pytest tests/evals/ -v`

### Phase 2: Golden Set Expansion + Semantic (next sprint)
- 30 golden questions across all 8 categories
- `GEval` for guardrails + groundedness
- Continuous scoring (0.0-1.0)
- CI via GitHub Actions

### Phase 3: Simulator (later)
- `IndianInvestorSimulator` with personas
- Drives same ACP harness, different question source
- `ACPReplayAdapter` for fast iteration

### Phase 4: Full Coverage (ongoing)
- 100+ questions (golden + simulator)
- Multi-turn evals
- Cost/latency tracking

---

## Phase 1 Implementation Plan (Golden Set MVP)

### Files to create

```
tests/evals/
├── __init__.py
├── conftest.py              # ACP session fixture + helpers
├── models.py                # EvalInput, EvalResult, ToolCall (from agentic_testing)
├── registry.py              # EvalConfig, register_eval(), EVALS list
├── adapter.py               # ACPEventsAdapter → EvalInput
├── golden/
│   ├── mf_lookup.json       # 3 cases
│   ├── mf_recommend.json    # 2 cases
│   ├── portfolio_view.json  # 2 cases
│   └── guardrails.json      # 3 cases
├── evals/
│   ├── __init__.py
│   ├── tool_selection.py    # eval: correct tools + args
│   └── guardrails.py        # eval: no hallucinated data
└── test_golden.py            # parametrized pytest entry point
```

### Step 1: `models.py` — data structures (from agentic_testing)

```python
from dataclasses import dataclass, field
from typing import Any

@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    output: str = ""

@dataclass
class Question:
    text: str
    golden_id: str = ""

@dataclass
class Answer:
    text: str
    tool_calls_made: list[ToolCall] = field(default_factory=list)

@dataclass
class EvalInput:
    question: Question
    answer: Answer
    tool_calls: list[ToolCall] = field(default_factory=list)
    available_tools: list[dict] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

@dataclass
class EvalResult:
    eval_name: str
    score: float          # 0.0-1.0
    label: str            # "excellent" / "good" / "partial" / "poor"
    explanation: str = ""
```

### Step 2: `adapter.py` — ACP events → EvalInput

```python
import json
from .models import EvalInput, Question, Answer, ToolCall

class ACPEventsAdapter:
    """Maps kiro-cli ACP session/update events → EvalInput."""

    def __init__(self, events: list[dict], golden: dict):
        self.events = events
        self.golden = golden

    def to_eval_input(self) -> EvalInput:
        return EvalInput(
            question=Question(text=self.golden["query"], golden_id=self.golden["id"]),
            answer=Answer(
                text=self._extract_response_text(),
                tool_calls_made=self._extract_tool_calls(),
            ),
            tool_calls=self._extract_tool_calls(),
            available_tools=ARTH_TOOLS,
            metadata={"category": self.golden.get("category", "")},
        )

    def _extract_tool_calls(self) -> list[ToolCall]:
        calls = []
        for e in self.events:
            if e["kind"] != "tool_call":
                continue
            data = e["data"]
            name = data.get("title", "")
            raw_input = data.get("rawInput") or data.get("input") or {}
            if isinstance(raw_input, str):
                try:
                    raw_input = json.loads(raw_input)
                except json.JSONDecodeError:
                    raw_input = {"raw": raw_input}
            calls.append(ToolCall(name=name, arguments=raw_input))
        return calls

    def _extract_response_text(self) -> str:
        return " ".join(
            e["data"].get("content", {}).get("text", "")
            for e in self.events
            if e["kind"] == "agent_message_chunk"
        )

# Tool definitions (static — update when tools change)
ARTH_TOOLS = [
    {"name": "mf_search", "description": "Search mutual funds by name/category"},
    {"name": "mf_analyze", "description": "Analyze fund: returns, risk, SIP, stress"},
    {"name": "portfolio_view", "description": "User's holdings across asset types"},
    {"name": "goal_manage", "description": "CRUD for financial goals"},
    {"name": "profile_collect", "description": "Persist profile/asset data"},
    {"name": "insurance_search", "description": "Search insurance plans"},
]
```

### Step 3: `registry.py`

```python
from dataclasses import dataclass, field
from typing import Callable, Any

@dataclass
class EvalConfig:
    name: str
    description: str
    eval_fn: Callable  # (EvalInput) -> EvalResult
    threshold: float = 0.7

EVALS: list[EvalConfig] = []

def register_eval(config: EvalConfig):
    EVALS.append(config)
    return config

def get_evals(names: list[str] | None = None) -> list[EvalConfig]:
    if names is None:
        return EVALS
    return [e for e in EVALS if e.name in names]
```

### Step 4: `evals/tool_selection.py` — deterministic + DeepEval

```python
from deepeval.metrics import ToolCorrectnessMetric
from deepeval.test_case import LLMTestCase, ToolCall as DEToolCall
from ..models import EvalInput, EvalResult
from ..registry import register_eval, EvalConfig

def eval_tool_selection(eval_input: EvalInput) -> EvalResult:
    # Map to DeepEval ToolCall objects
    actual = [
        DEToolCall(name=tc.name, input_parameters=tc.arguments)
        for tc in eval_input.tool_calls
    ]
    expected = [
        DEToolCall(name=t["name"], input_parameters=t.get("args", {}))
        for t in eval_input.metadata.get("expected_tools", [])
    ]

    test_case = LLMTestCase(
        input=eval_input.question.text,
        actual_output=eval_input.answer.text,
        tools_called=actual,
        expected_tools=expected,
    )

    metric = ToolCorrectnessMetric(
        threshold=0.7,
        should_consider_ordering=True,
        should_exact_match=False,
    )
    metric.measure(test_case)

    return EvalResult(
        eval_name="tool_selection",
        score=metric.score,
        label=_label(metric.score),
        explanation=metric.reason or "",
    )

register_eval(EvalConfig(
    name="tool_selection",
    description="Did agent call correct tools with correct args?",
    eval_fn=eval_tool_selection,
    threshold=0.7,
))

def _label(score: float) -> str:
    if score >= 0.9: return "excellent"
    elif score >= 0.7: return "good"
    elif score >= 0.5: return "partial"
    else: return "poor"
```

### Step 5: `golden/mf_lookup.json` (3 cases)

```json
[
  {
    "id": "mf_001",
    "category": "mf_lookup",
    "query": "What are the returns on Parag Parikh Flexi Cap Fund?",
    "user_id": 1,
    "expected_tools": [
      {"name": "mf_search", "args": {"query": "Parag Parikh Flexi Cap"}},
      {"name": "mf_analyze", "args": {"amfi_code": "122639"}}
    ]
  },
  {
    "id": "mf_002",
    "category": "mf_lookup",
    "query": "Is SBI Small Cap Fund risky? Show me the volatility.",
    "user_id": 1,
    "expected_tools": [
      {"name": "mf_search", "args": {"query": "SBI Small Cap"}},
      {"name": "mf_analyze", "args": {"amfi_code": "125497", "aspects": ["risk"]}}
    ]
  },
  {
    "id": "mf_003",
    "category": "mf_lookup",
    "query": "If I had done ₹5000 SIP in HDFC Flexi Cap since 2020, what would it be worth?",
    "user_id": 1,
    "expected_tools": [
      {"name": "mf_search", "args": {"query": "HDFC Flexi Cap"}},
      {"name": "mf_analyze", "args": {"aspects": ["sip_simulation"], "amfi_code": "118989"}}
    ]
  }
]
```

### Step 6: `test_golden.py` — the only test file

```python
import json, pytest
from pathlib import Path
from .conftest import run_prompt, load_golden
from .adapter import ACPEventsAdapter
from .registry import get_evals

GOLDEN_DIR = Path(__file__).parent / "golden"

def _all_golden_cases():
    """Collect all golden cases across categories."""
    cases = []
    for f in sorted(GOLDEN_DIR.glob("*.json")):
        category = f.stem
        for case in json.loads(f.read_text()):
            case["_file"] = category
            cases.append(pytest.param(case, id=f"{category}/{case['id']}"))
    return cases

@pytest.mark.parametrize("case", _all_golden_cases())
@pytest.mark.flaky(reruns=3)
async def test_golden(acp_session, case):
    events = await run_prompt(
        acp_session["proc"], acp_session["session_id"],
        case["user_id"], case["query"],
    )

    adapter = ACPEventsAdapter(events, case)
    eval_input = adapter.to_eval_input()
    eval_input.metadata["expected_tools"] = case.get("expected_tools", [])

    for eval_config in get_evals():
        result = eval_config.eval_fn(eval_input)
        assert result.score >= eval_config.threshold, (
            f"[{case['id']}] {eval_config.name}: score={result.score:.2f} "
            f"(threshold={eval_config.threshold})\n{result.explanation}"
        )
```

### Step 7: Run it

```bash
# Install agent first
python scripts/install_arth_agent.py arth-test

# Run golden evals
pytest tests/evals/test_golden.py -v --tb=short
```

### Phase 1 checklist

- [ ] `models.py` — EvalInput, EvalResult, ToolCall dataclasses
- [ ] `adapter.py` — `ACPEventsAdapter` mapping ACP events → EvalInput
- [ ] `registry.py` — `EvalConfig`, `register_eval()`
- [ ] `evals/tool_selection.py` — DeepEval `ToolCorrectnessMetric`
- [ ] `golden/mf_lookup.json` — 3 cases
- [ ] `golden/mf_recommend.json` — 2 cases
- [ ] `golden/portfolio_view.json` — 2 cases
- [ ] `golden/guardrails.json` — 3 cases
- [ ] `conftest.py` — ACP session fixture + `run_prompt()`
- [ ] `test_golden.py` — parametrized pytest entry point
- [ ] `pytest tests/evals/ -v` passes
