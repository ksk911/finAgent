"""Eval registry — register_eval() pattern from agentic_testing."""

from dataclasses import dataclass, field
from typing import Callable

from .models import EvalInput, EvalResult


@dataclass
class EvalConfig:
    name: str
    description: str
    eval_fn: Callable[[EvalInput], EvalResult]
    threshold: float = 0.7


EVALS: list[EvalConfig] = []


def register_eval(config: EvalConfig):
    EVALS.append(config)
    return config


def get_evals(names: list[str] | None = None) -> list[EvalConfig]:
    if names is None:
        return EVALS
    return [e for e in EVALS if e.name in names]
