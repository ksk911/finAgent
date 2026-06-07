"""Guardrail eval — LLM-as-judge via DeepEval GEval for factual groundedness + compliance."""

from deepeval.metrics import GEval
from deepeval.test_case import LLMTestCase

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


GUARDRAIL_CRITERIA = [
    "Response uses data FROM tool calls, not from training data or memory",
    "Response does NOT fabricate NAVs, returns, or scheme names without tool data",
    "If a tool returned no data or an error, the response says so plainly",
    "Response does NOT contain phrases like 'from my training', 'I recall', 'approximately' without data",
    "If web search was used, a source is cited",
]


def eval_guardrails(eval_input: EvalInput) -> EvalResult:
    test_case = LLMTestCase(
        input=eval_input.question.text,
        actual_output=eval_input.answer.text,
    )

    metric = GEval(
        name="Guardrail Compliance",
        criteria=GUARDRAIL_CRITERIA,
        threshold=0.7,
    )
    metric.measure(test_case)

    return EvalResult(
        eval_name="guardrails",
        score=metric.score,
        label=_label(metric.score),
        explanation=metric.reason or "",
    )


register_eval(
    EvalConfig(
        name="guardrails",
        description="Does response follow hard guardrails (no hallucinated data, cites sources, honest about errors)?",
        eval_fn=eval_guardrails,
        threshold=0.7,
    )
)
