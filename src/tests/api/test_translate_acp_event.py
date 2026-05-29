"""Test _translate_acp_event — the ACTUAL code path that produces SSE output.

This tests the function in chat.py that converts ACPEvent objects to SSE strings.
This is the real runtime path (not EventTranslator class which is unused at runtime).
"""
import pytest
from dataclasses import dataclass
from typing import Any

from finagent.kiro.acp_manager import ACPEvent
from finagent.kiro.event_translator import EventTranslator
from finagent.api.chat import _translate_acp_event


async def _collect(agen):
    """Collect all items from an async generator."""
    results = []
    async for item in agen:
        results.append(item)
    return results


@pytest.fixture
def translator():
    return EventTranslator()


class TestToolCallChunkTranslation:
    """tool_call_chunk events — the first event when a tool starts."""

    @pytest.mark.asyncio
    async def test_raw_tool_name_resolved(self, translator):
        """ACP sends title='mf_search' → should become friendly."""
        event = ACPEvent(kind="tool_call_chunk", data={"title": "mf_search"}, session_id="s1")
        result = await _collect(_translate_acp_event(translator, event))
        assert result == ["[ACTION_STATUS] Searching mutual funds..."]

    @pytest.mark.asyncio
    async def test_running_format_in_title(self, translator):
        """ACP sends title='Running: @arth-tools/mf_search' → should resolve."""
        event = ACPEvent(
            kind="tool_call_chunk",
            data={"title": "Running: @arth-tools/mf_search"},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        assert result == ["[ACTION_STATUS] Searching mutual funds..."]

    @pytest.mark.asyncio
    async def test_skill_read_suppressed(self, translator):
        """ACP sends title='Reading SKILL.md:1' → should be suppressed."""
        event = ACPEvent(
            kind="tool_call_chunk",
            data={"title": "Reading SKILL.md:1"},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        assert result == []

    @pytest.mark.asyncio
    async def test_no_title_suppressed(self, translator):
        """ACP sends no title → should be suppressed."""
        event = ACPEvent(kind="tool_call_chunk", data={}, session_id="s1")
        result = await _collect(_translate_acp_event(translator, event))
        assert result == []


class TestToolCallTranslation:
    """tool_call events — when the full tool call is received."""

    @pytest.mark.asyncio
    async def test_status_running_format(self, translator):
        """ACP sends status='Running: @arth-tools/mf_search' → friendly."""
        event = ACPEvent(
            kind="tool_call",
            data={"title": "mf_search", "status": "Running: @arth-tools/mf_search"},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        assert result == ["[ACTION_STATUS] Searching mutual funds..."]

    @pytest.mark.asyncio
    async def test_contextual_with_query(self, translator):
        """ACP sends rawInput with query → contextual status."""
        event = ACPEvent(
            kind="tool_call",
            data={
                "title": "mf_search",
                "status": "Running: @arth-tools/mf_search",
                "rawInput": {"query": "large cap direct"},
            },
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        assert result == ["[ACTION_STATUS] Searching mutual funds: 'large cap direct'..."]

    @pytest.mark.asyncio
    async def test_contextual_goal_manage(self, translator):
        """goal_manage with action and name → contextual status."""
        event = ACPEvent(
            kind="tool_call",
            data={
                "title": "goal_manage",
                "status": "Running: @arth-tools/goal_manage",
                "rawInput": {"action": "create", "goal_name": "Retirement"},
            },
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        assert result == ["[ACTION_STATUS] Updating your goals: 'create 'Retirement''..."]

    @pytest.mark.asyncio
    async def test_contextual_mf_analyze(self, translator):
        """mf_analyze with scheme_name → contextual status."""
        event = ACPEvent(
            kind="tool_call",
            data={
                "title": "mf_analyze",
                "rawInput": '{"scheme_name": "Parag Parikh Flexi Cap", "amfi_code": "122639"}',
            },
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        assert result == ["[ACTION_STATUS] Analyzing fund performance: 'Parag Parikh Flexi Cap'..."]

    @pytest.mark.asyncio
    async def test_title_only_no_status(self, translator):
        """ACP sends title only → resolve title."""
        event = ACPEvent(
            kind="tool_call",
            data={"title": "goal_manage"},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        assert result == ["[ACTION_STATUS] Updating your goals..."]

    @pytest.mark.asyncio
    async def test_portfolio_view(self, translator):
        """portfolio_view tool → friendly message."""
        event = ACPEvent(
            kind="tool_call",
            data={"status": "Running: @arth-tools/portfolio_view"},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        assert result == ["[ACTION_STATUS] Looking up your portfolio..."]

    @pytest.mark.asyncio
    async def test_skill_read_in_status_suppressed(self, translator):
        """ACP sends status='Reading SKILL.md:1...' → suppressed."""
        event = ACPEvent(
            kind="tool_call",
            data={"title": "Reading SKILL.md:1", "status": "Reading SKILL.md:1"},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        assert result == []


class TestToolCallUpdateTranslation:
    """tool_call_update events — status updates during/after tool execution."""

    @pytest.mark.asyncio
    async def test_completed_no_ui_is_silent(self, translator):
        """completed without ui_component → no output (silent)."""
        event = ACPEvent(
            kind="tool_call_update",
            data={"toolCallId": "tc1", "status": "completed", "rawOutput": '{"agent_summary": "done"}'},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        assert result == []

    @pytest.mark.asyncio
    async def test_completed_with_ui_emits_action(self, translator):
        """completed with ui_component → emits [ACTION:component]."""
        import json
        event = ACPEvent(
            kind="tool_call_update",
            data={
                "toolCallId": "tc1",
                "status": "completed",
                "rawOutput": json.dumps({
                    "agent_summary": "Found funds",
                    "ui_component": "fund_card",
                    "ui_data": {"name": "Axis Bluechip"},
                }),
            },
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        assert len(result) == 1
        assert result[0].startswith("[ACTION:fund_card]")

    @pytest.mark.asyncio
    async def test_running_status_resolved(self, translator):
        """running status with title → friendly message."""
        event = ACPEvent(
            kind="tool_call_update",
            data={"toolCallId": "tc1", "status": "running", "title": "mf_analyze"},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        assert result == ["[ACTION_STATUS] Analyzing fund performance..."]

    @pytest.mark.asyncio
    async def test_arbitrary_running_status(self, translator):
        """ACP sends status='Running: @arth-tools/profile_collect' in update."""
        event = ACPEvent(
            kind="tool_call_update",
            data={"toolCallId": "tc1", "status": "Running: @arth-tools/profile_collect"},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        assert result == ["[ACTION_STATUS] Saving your details..."]


class TestEndToEndSequence:
    """Simulate a real multi-tool turn as seen in the screenshot."""

    @pytest.mark.asyncio
    async def test_mf_search_three_calls(self, translator):
        """Simulate: skill read → mf_search x3 → text response.
        
        Should produce: only mf_search status messages (skill read suppressed,
        no ✅ Done between calls).
        """
        events = [
            # Skill read (should be suppressed)
            ACPEvent(kind="tool_call_chunk", data={"title": "Reading SKILL.md:1"}, session_id="s1"),
            ACPEvent(kind="tool_call_update", data={"toolCallId": "tc0", "status": "completed", "rawOutput": '{"text": "skill content"}'}, session_id="s1"),
            # First mf_search
            ACPEvent(kind="tool_call_chunk", data={"title": "Running: @arth-tools/mf_search"}, session_id="s1"),
            ACPEvent(kind="tool_call", data={"title": "mf_search", "status": "Running: @arth-tools/mf_search"}, session_id="s1"),
            ACPEvent(kind="tool_call_update", data={"toolCallId": "tc1", "status": "completed", "rawOutput": '{"agent_summary": "found 1 result"}'}, session_id="s1"),
            # Second mf_search
            ACPEvent(kind="tool_call_chunk", data={"title": "Running: @arth-tools/mf_search"}, session_id="s1"),
            ACPEvent(kind="tool_call", data={"title": "mf_search", "status": "Running: @arth-tools/mf_search"}, session_id="s1"),
            ACPEvent(kind="tool_call_update", data={"toolCallId": "tc2", "status": "completed", "rawOutput": '{"agent_summary": "found 5 results"}'}, session_id="s1"),
            # Third mf_search
            ACPEvent(kind="tool_call_chunk", data={"title": "Running: @arth-tools/mf_search"}, session_id="s1"),
            ACPEvent(kind="tool_call", data={"title": "mf_search", "status": "Running: @arth-tools/mf_search"}, session_id="s1"),
            ACPEvent(kind="tool_call_update", data={"toolCallId": "tc3", "status": "completed", "rawOutput": '{"agent_summary": "found 3 results"}'}, session_id="s1"),
            # Agent text
            ACPEvent(kind="agent_message_chunk", data={"content": {"type": "text", "text": "Here are the results."}}, session_id="s1"),
            ACPEvent(kind="end_turn", data={"stopReason": "end_turn"}, session_id="s1"),
        ]

        all_sse = []
        for event in events:
            async for sse in _translate_acp_event(translator, event):
                all_sse.append(sse)

        # Should NOT contain any raw @arth-tools strings
        for sse in all_sse:
            assert "@arth-tools" not in sse, f"Raw @arth-tools leaked: {sse}"
            assert "SKILL.md" not in sse, f"Internal SKILL.md leaked: {sse}"
            assert "✅ Done" not in sse, f"✅ Done should not appear: {sse}"

        # Should contain friendly messages
        assert "[ACTION_STATUS] Searching mutual funds..." in all_sse
        assert "Here are the results." in all_sse
        assert "[DONE]" in all_sse

        # Count: each mf_search call emits chunk + call = 2 statuses per call
        # But they're the same text so frontend deduplicates. Backend emits all.
        status_events = [s for s in all_sse if s.startswith("[ACTION_STATUS]")]
        assert all("Searching mutual funds" in s for s in status_events)
