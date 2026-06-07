"""Golden set eval tests — parametrized across all categories."""

import json
from pathlib import Path

import pytest

from .conftest import run_prompt, GOLDEN_DIR
from .adapter import ACPEventsAdapter

# Import evals to trigger registration
from .evals import tool_selection, guardrails  # noqa: F401

from .registry import get_evals


def _all_golden_cases():
    """Collect all golden cases across all categories."""
    cases = []
    for f in sorted(GOLDEN_DIR.glob("*.json")):
        category = f.stem
        for case in json.loads(f.read_text()):
            case["_file"] = category
            cases.append(pytest.param(case, id=f"{category}/{case['id']}"))
    return cases


@pytest.mark.parametrize("case", _all_golden_cases())
async def test_golden(acp_session, case):
    """Run one golden case: send prompt, collect events, run all registered evals."""
    events = await run_prompt(
        acp_session["proc"],
        acp_session["session_id"],
        case["user_id"],
        case["query"],
    )

    adapter = ACPEventsAdapter(events, case)
    eval_input = adapter.to_eval_input()

    failures = []
    for eval_config in get_evals():
        result = eval_config.eval_fn(eval_input)
        if result.score < eval_config.threshold:
            failures.append(
                f"[{case['id']}] {eval_config.name}: "
                f"score={result.score:.2f} (threshold={eval_config.threshold:.2f}) "
                f"label={result.label}\n"
                f"  explanation: {result.explanation}"
            )

    if failures:
        pytest.fail("\n" + "\n".join(failures))
