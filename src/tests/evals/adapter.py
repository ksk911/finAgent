"""ACP events adapter — maps kiro-cli ACP session/update events to EvalInput."""

import json

from .models import EvalInput, Question, Answer, ToolCall

# Current Arth MCP tools (keep in sync with mcp_server/server.py)
ARTH_TOOLS = [
    {"name": "mf_search", "description": "Search mutual funds by name or category"},
    {"name": "mf_analyze", "description": "Analyze fund: CAGR, risk, Sharpe, drawdown, SIP simulation, stress tests"},
    {"name": "portfolio_view", "description": "View user's portfolio holdings across asset types (MF, FD, gold, real estate, loans)"},
    {"name": "goal_manage", "description": "Manage financial goals: create, update, link assets, delete"},
    {"name": "profile_collect", "description": "Persist structured profile and asset data from conversation"},
    # kiro-cli built-in tools (not MCP, but generate tool_call events)
    {"name": "web_search", "description": "Search the web for current information"},
    {"name": "web_fetch", "description": "Fetch content from a specific URL"},
]


class ACPEventsAdapter:
    """Maps raw kiro-cli ACP session/update events to EvalInput for scoring."""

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
            metadata={
                "category": self.golden.get("category", ""),
                "expected_tools": self.golden.get("expected_tools", []),
                "golden_id": self.golden["id"],
            },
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
                except (json.JSONDecodeError, TypeError):
                    raw_input = {"raw": raw_input}
            calls.append(ToolCall(name=name, arguments=raw_input))
        return calls

    def _extract_response_text(self) -> str:
        return " ".join(
            e.get("data", {}).get("content", {}).get("text", "")
            for e in self.events
            if e["kind"] == "agent_message_chunk"
        )
