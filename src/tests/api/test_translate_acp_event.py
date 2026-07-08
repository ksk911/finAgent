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


# ─────────────────────────────────────────────────────────────────────────────
# Web Search Citation Tests
# Tests the kiro-cli → chat.py → SSE pipeline for the "🔗 Web Sources" button.
# These show EXACT inputs (kiro JSON) and EXACT outputs (SSE strings).
# ─────────────────────────────────────────────────────────────────────────────
class TestWebSearchCitation:
    """Tests for native kiro-cli web_search citation in the real chat.py pipeline.

    kiro-cli enforces the JSON contract at the ACP level — it always sends:
      rawOutput = {"items": [{"Json": {"results": [{"url": ..., "domain": ..., "title": ...}]}}]}

    We parse this and emit [ACTION:CITATION] so the frontend shows the
    '🔗 Web Sources' dropdown button with source links.
    """

    @pytest.mark.asyncio
    async def test_happy_path_with_domain(self, translator):
        """kiro INPUT:  rawOutput with 2 results, both having domain field.
           EXPECTED:    [ACTION:CITATION] with url+source for each.
        """
        import json
        raw_output = {
            "items": [{
                "Json": {
                    "results": [
                        {"title": "STI rises 1.6%", "url": "https://businesstimes.com.sg/sti", "domain": "businesstimes.com.sg", "snippet": "..."},
                        {"title": "Singapore stocks advance", "url": "https://ainvest.com/sg", "domain": "ainvest.com", "snippet": "..."},
                    ]
                }
            }]
        }
        event = ACPEvent(
            kind="tool_call_update",
            data={"toolCallId": "ws_1", "status": "completed", "rawOutput": raw_output},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))

        # Exactly one CITATION event
        citations = [r for r in result if r.startswith("[ACTION:CITATION]")]
        assert len(citations) == 1, f"Expected 1 CITATION, got: {result}"

        data = json.loads(citations[0].split(" ", 1)[1])
        assert len(data) == 2
        # domain is preferred as source label
        assert data[0] == {"url": "https://businesstimes.com.sg/sti", "source": "businesstimes.com.sg"}
        assert data[1] == {"url": "https://ainvest.com/sg", "source": "ainvest.com"}

    @pytest.mark.asyncio
    async def test_title_used_when_no_domain(self, translator):
        """kiro INPUT:  result has title but no domain field.
           EXPECTED:    title is used as source label.
        """
        import json
        raw_output = {
            "items": [{
                "Json": {
                    "results": [
                        {"title": "Nifty closes at record high", "url": "https://economictimes.com/nifty"}
                        # no "domain" field
                    ]
                }
            }]
        }
        event = ACPEvent(
            kind="tool_call_update",
            data={"toolCallId": "ws_2", "status": "completed", "rawOutput": raw_output},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        data = json.loads(result[0].split(" ", 1)[1])
        assert data[0]["source"] == "Nifty closes at record high"  # falls back to title

    @pytest.mark.asyncio
    async def test_url_used_when_no_domain_or_title(self, translator):
        """kiro INPUT:  result has only url, no domain or title.
           EXPECTED:    url used as source label.
        """
        import json
        raw_output = {
            "items": [{"Json": {"results": [{"url": "https://example.com/page"}]}}]
        }
        event = ACPEvent(
            kind="tool_call_update",
            data={"toolCallId": "ws_3", "status": "completed", "rawOutput": raw_output},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        data = json.loads(result[0].split(" ", 1)[1])
        assert data[0] == {"url": "https://example.com/page", "source": "https://example.com/page"}

    @pytest.mark.asyncio
    async def test_result_without_url_is_skipped(self, translator):
        """kiro INPUT:  one result has no URL (bad data), one has URL.
           EXPECTED:    only the URL-bearing result is cited.
        """
        import json
        raw_output = {
            "items": [{"Json": {"results": [
                {"title": "No URL here"},           # ← skipped
                {"title": "Has URL", "url": "https://good.com", "domain": "good.com"},
            ]}}]
        }
        event = ACPEvent(
            kind="tool_call_update",
            data={"toolCallId": "ws_4", "status": "completed", "rawOutput": raw_output},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        data = json.loads(result[0].split(" ", 1)[1])
        assert len(data) == 1
        assert data[0]["url"] == "https://good.com"

    @pytest.mark.asyncio
    async def test_all_results_missing_url_emits_nothing(self, translator):
        """kiro INPUT:  results array present but none have URLs.
           EXPECTED:    no CITATION event (silent).
        """
        raw_output = {
            "items": [{"Json": {"results": [{"title": "No link"}, {"snippet": "Also no link"}]}}]
        }
        event = ACPEvent(
            kind="tool_call_update",
            data={"toolCallId": "ws_5", "status": "completed", "rawOutput": raw_output},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        citations = [r for r in result if r.startswith("[ACTION:CITATION]")]
        assert citations == []

    @pytest.mark.asyncio
    async def test_empty_results_array_emits_nothing(self, translator):
        """kiro INPUT:  results is [] (search returned nothing).
           EXPECTED:    no CITATION event (silent).
        """
        raw_output = {"items": [{"Json": {"results": []}}]}
        event = ACPEvent(
            kind="tool_call_update",
            data={"toolCallId": "ws_6", "status": "completed", "rawOutput": raw_output},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        assert result == []

    @pytest.mark.asyncio
    async def test_malformed_no_results_key(self, translator):
        """kiro INPUT:  items present but Json has no 'results' key (wrong tool).
           EXPECTED:    no CITATION, no crash.
        """
        raw_output = {"items": [{"Json": {"content": "something else"}}]}
        event = ACPEvent(
            kind="tool_call_update",
            data={"toolCallId": "ws_7", "status": "completed", "rawOutput": raw_output},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        citations = [r for r in result if r.startswith("[ACTION:CITATION]")]
        assert citations == []

    @pytest.mark.asyncio
    async def test_rawoutput_as_json_string(self, translator):
        """kiro INPUT:  rawOutput is a JSON string (double-encoded), not a dict.
           EXPECTED:    parsed correctly, CITATION emitted.
        """
        import json
        raw_output_str = json.dumps({
            "items": [{"Json": {"results": [
                {"title": "Result", "url": "https://result.com", "domain": "result.com"}
            ]}}]
        })
        event = ACPEvent(
            kind="tool_call_update",
            data={"toolCallId": "ws_8", "status": "completed", "rawOutput": raw_output_str},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        citations = [r for r in result if r.startswith("[ACTION:CITATION]")]
        assert len(citations) == 1

    @pytest.mark.asyncio
    async def test_two_web_searches_in_one_turn(self, translator):
        """kiro INPUT:  agent calls web_search twice in one turn (two queries).
           EXPECTED:    two separate [ACTION:CITATION] events.
                        (frontend merges them into one button — see renderCitation)
        """
        import json
        def ws_event(tool_id, url, domain):
            return ACPEvent(
                kind="tool_call_update",
                data={"toolCallId": tool_id, "status": "completed", "rawOutput": {
                    "items": [{"Json": {"results": [{"title": "R", "url": url, "domain": domain}]}}]
                }},
                session_id="s1",
            )

        events = [
            ws_event("ws_a", "https://source1.com", "source1.com"),
            ws_event("ws_b", "https://source2.com", "source2.com"),
        ]

        all_sse = []
        for event in events:
            async for sse in _translate_acp_event(translator, event):
                all_sse.append(sse)

        citations = [r for r in all_sse if r.startswith("[ACTION:CITATION]")]
        assert len(citations) == 2
        data1 = json.loads(citations[0].split(" ", 1)[1])
        data2 = json.loads(citations[1].split(" ", 1)[1])
        assert data1[0]["url"] == "https://source1.com"
        assert data2[0]["url"] == "https://source2.com"

    @pytest.mark.asyncio
    async def test_knowledge_search_does_not_emit_citation(self, translator):
        """kiro INPUT:  knowledge_search returns KB_CITATION (our MCP tool, not web search).
           EXPECTED:    [ACTION:KB_CITATION] is emitted, NOT [ACTION:CITATION].
                        This ensures KB results never show as 'Web Sources'.
        """
        import json
        # Our knowledge_search MCP tool returns this format via kiro envelope
        kb_payload = json.dumps({
            "ui_component": "KB_CITATION",
            "agent_summary": "Found 3 relevant docs",
        })
        raw_output = {
            "items": [{"Json": {"content": [{"type": "text", "text": kb_payload}], "isError": False}}]
        }
        event = ACPEvent(
            kind="tool_call_update",
            data={"toolCallId": "kb_1", "status": "completed", "rawOutput": raw_output},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        # KB_CITATION has no ui_data so nothing emits — but it must NOT emit CITATION
        web_citations = [r for r in result if r.startswith("[ACTION:CITATION]")]
        assert web_citations == [], f"KB result must NOT show as Web Sources: {result}"

    @pytest.mark.asyncio
    async def test_collision_guard_non_search_items(self, translator):
        """kiro INPUT:  some other tool coincidentally has an 'items' key at root.
           EXPECTED:    our parser doesn't mistake it for web_search, no CITATION.
        """
        raw_output = {"items": ["plain string", 42]}  # not the kiro web_search shape
        event = ACPEvent(
            kind="tool_call_update",
            data={"toolCallId": "other_1", "status": "completed", "rawOutput": raw_output},
            session_id="s1",
        )
        result = await _collect(_translate_acp_event(translator, event))
        citations = [r for r in result if r.startswith("[ACTION:CITATION]")]
        assert citations == []
