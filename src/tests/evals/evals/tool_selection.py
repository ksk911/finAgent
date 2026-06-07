"""Tool selection eval — deterministic check via DeepEval ToolCorrectnessMetric."""

from deepeval.metrics import ToolCorrectnessMetric
from deepeval.test_case import LLMTestCase, ToolCall as DEToolCall

from ..models import EvalInput, EvalResult
from ..registry import register_eval, EvalConfig


def _label(score: float) -> str:
    if score >= 0.9:
        return "excellent"
    elif score >= 0.7:
        return "good"
    elif score >= 0.5:
        return "partial"
    else:
        return "poor"


def eval_tool_selection(eval_input: EvalInput) -> EvalResult:
    expected_tools = eval_input.metadata.get("expected_tools", [])

    actual = [
        DEToolCall(name=tc.name, input_parameters=tc.arguments)
        for tc in eval_input.tool_calls
    ]
    expected = [
        DEToolCall(name=t["name"], input_parameters=t.get("args", {}))
        for t in expected_tools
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


register_eval(
    EvalConfig(
        name="tool_selection",
        description="Did agent call correct tools in correct order with correct args?",
        eval_fn=eval_tool_selection,
        threshold=0.7,
    )
)
