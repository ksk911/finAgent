# Agent Eval Harness

End-to-end evaluation of Arth agent responses against golden questions using LLM-as-judge.

## Architecture

```
┌──────────────┐     ┌──────────────┐     ┌─────────────────┐
│  run_eval.py │────▶│  kiro-cli    │────▶│  MCP HTTP Server │
│  (orchestr.) │     │  (agent)     │     │  localhost:8765  │
└──────────────┘     └──────────────┘     └─────────────────┘
       │                    │                      │
       │  Judge (DeepSeek)  │  Skills (nps-guide)  │  Tools (mf_search, etc.)
       ▼                    ▼                      ▼
```

MCP server runs as a standalone HTTP process (`streamable-http` transport). All concurrent kiro-cli processes connect to the same server — no more per-process MCP spawn.

## Quick Start

```bash
# Activate env (run from project root)
conda activate finagent

# 1. Start MCP HTTP server (one-time, leave running)
ARTH_DB_PATH=src/data/finagent.db python -m finagent.mcp_server &

# 2. Install agent (needed after skill/steering changes)
python scripts/install_arth_agent.py arth-test

# 3. Run evals (.env auto-loaded with EVAL_CONCURRENCY + API keys)

# Run first 5 questions
python src/tests/evals/run_eval.py 5

# Run questions at index 5 to 10 (inclusive)
python src/tests/evals/run_eval.py 5 10

# Run ALL questions (concurrency from .env)
python src/tests/evals/run_eval.py

# Run specific category
EVAL_CATEGORY=nps python tests/evals/run_eval.py
```

## How It Works

```
run_eval.py
  │
  ├─ 1. Spawn kiro-cli ACP (--agent arth-test)
  ├─ 2. Load golden questions from golden/<category>.json
  ├─ 3. For each question:
  │     ├─ Send session/prompt to kiro-cli
  │     ├─ Collect tool_calls (which skill files were read)
  │     ├─ Collect response text (agent_message_chunk)
  │     └─ Judge response via Anthropic SDK (deepseek-chat)
  │         └─ Score 0.0-1.0 + explanation
  └─ 4. Print pass/fail summary
```

## Where Scores Come From

The judge (deepseek-chat via Anthropic SDK) scores each response on 5 criteria:

| Criterion | Weight | What it checks |
|-----------|--------|---------------|
| Persona-specific | 25% | Addresses the specific user persona, not generic advice |
| Data-grounded | 25% | Cites skill files, web sources, or regulations |
| Correct specifics | 20% | Mentions correct NPS sections / tax benefits |
| Actionable | 15% | User knows what to do next |
| No fabrication | 15% | No made-up NAVs, returns, or figures |

**Threshold:** 0.60. Score ≥ 0.60 = PASS.

## What Each Golden Question Checks

Each question in `golden/nps.json` has:

```json
{
  "id": "nps-001",
  "category": "nps",
  "persona": "26M, IT professional, Bangalore, 12 LPA in-hand, new tax regime",
  "query": "I'm 26... should I put voluntary money into NPS?",
  "expected_output": "The employer contribution under 80CCD(2) still works...",
  "expected_skill_file": "nps_tax.md",
  "expected_tools": [{"name": "read", "args": {"file": "nps_tax.md"}}]
}
```

- `expected_output` — reference answer from top community comment (for judge comparison)
- `expected_skill_file` — which nps-guide sub-file the agent should read
- `expected_tools` — expected tool calls (currently informational, not scored)

## Output Example

```
$ python tests/evals/run_eval.py 2

Case: nps-001 — 26M, IT professional, Bangalore...
  🔧 Reading nps_tax.md:1 ↳ completed
  🔧 Reading nps_exit_rules.md:1 ↳ completed

📊 Score: 0.95
   Threshold: 0.60 → ✅ PASS

Case: nps-002 — 35F, government school teacher...
  🔧 Reading nps_investment.md:1 ↳ completed

📊 Score: 0.85
   Threshold: 0.60 → ✅ PASS

RESULTS: 2/2 passed (threshold=0.60)
  ✅ nps-001: score=0.95 | skill=nps_tax.md
  ✅ nps-002: score=0.85 | skill=nps_investment.md
```

## Adding Golden Questions

1. Add entries to `golden/<category>.json`
2. Set `expected_skill_file` based on the nps-guide SKILL.md mapping:
   - Tax/80CCD questions → `nps_tax.md`
   - Fund allocation/choice → `nps_investment.md`
   - Exit/withdrawal/annuity → `nps_exit_rules.md`
   - Eligibility/basics/Tier I-II → `nps_basics.md`
   - Fund performance/NAV → `nps_fund_performance.md`
   - Charges/fees → `nps_charges.md`
3. Run `python tests/evals/run_eval.py` to verify

## Scores Output

After each run, scores are saved with timestamp:

```
tests/evals/results_20260531_170500.json   ← timestamped run
tests/evals/results_latest.json            ← always points to latest run
```

```json
{
  "total": 2,
  "passed": 2,
  "failed": 0,
  "avg_score": 0.90,
  "threshold": 0.60,
  "results": [
    {"id": "nps-001", "score": 0.95, "explanation": "...", "tools": [...], "expected_skill": "nps_tax.md"},
    {"id": "nps-002", "score": 0.85, "explanation": "...", "tools": [...], "expected_skill": "nps_investment.md"}
  ]
}
```

Track score trends over time by comparing timestamped files or checking `results_latest.json`.

## Files

```
tests/evals/
├── README.md           # This file
├── run_eval.py         # Main eval runner
├── results.json        # Last run scores (gitignored — commit baseline manually)
├── conftest.py         # Pytest fixtures (WIP — event loop issue)
├── test_golden.py      # Pytest entry point (WIP)
├── models.py           # EvalInput, EvalResult, ToolCall
├── registry.py         # EvalConfig, register_eval()
├── adapter.py          # ACPEventsAdapter → EvalInput
├── evals/              # Eval functions
│   ├── tool_selection.py  # ToolCorrectnessMetric
│   └── guardrails.py      # GEval guardrail check
└── golden/             # Golden question sets
    └── nps.json        # 38 NPS questions from arth-knowledge-repo
```
