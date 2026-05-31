"""Data models for eval harness — adapted from agentic_testing patterns."""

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
    score: float
    label: str
    explanation: str = ""
