"""Unit tests for EventTranslator — ACP events → legacy SSE vocabulary.

Covers the mapping rules from Requirement 7:
- R7.2: agent_message_chunk → plain text
- R7.3: tool result with ui_component/ui_data → [ACTION:{component}] {json}
- R7.4: tool_call / tool_call_update with status → [ACTION_STATUS] ...
- R7.5: end_turn → [DONE]
- R5.5: ui_data stripped from model context
"""

import json
import pytest

from finagent.kiro.event_translator import EventTranslator


# --- Helpers ---

async def _collect(aiter):
    """Collect all items from an async iterator into a list."""
    results = []
    async for item in aiter:
        results.append(item)
    return results


async def _async_iter(items):
    """Create an async iterator from a list of items."""
    for item in items:
        yield item


# --- Fixtures ---

@pytest.fixture
def translator():
    return EventTranslator()


# --- Tests: agent_message_chunk (R7.2) ---

class TestAgentMessageChunk:
    """R7.2: agent_message_chunk → emit text content as plain SSE text event."""

    @pytest.mark.asyncio
    async def test_text_content_dict(self, translator):
        """agent_message_chunk with content dict emits text."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": "Hello, "},
                    }
                },
            },
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": "how can I help?"},
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == ["Hello, ", "how can I help?"]

    @pytest.mark.asyncio
    async def test_text_content_string(self, translator):
        """agent_message_chunk with string content emits text."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": "Direct text content",
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == ["Direct text content"]

    @pytest.mark.asyncio
    async def test_empty_text_not_emitted(self, translator):
        """agent_message_chunk with empty text emits nothing."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": ""},
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == []

    @pytest.mark.asyncio
    async def test_none_content_not_emitted(self, translator):
        """agent_message_chunk with None content emits nothing."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": None,
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == []


# --- Tests: tool_call (R7.4) ---

class TestToolCall:
    """R7.4: tool_call with status/title → [ACTION_STATUS]."""

    @pytest.mark.asyncio
    async def test_tool_call_with_status(self, translator):
        """tool_call with status field resolves to friendly text."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call",
                        "toolCallId": "tc_1",
                        "title": "goal_manage",
                        "status": "Running: @arth-tools/goal_manage",
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == ["[ACTION_STATUS] Updating your goals..."]

    @pytest.mark.asyncio
    async def test_tool_call_with_title_only(self, translator):
        """tool_call with title but no status emits [ACTION_STATUS] with title."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call",
                        "toolCallId": "tc_2",
                        "title": "mf_analyze",
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == ["[ACTION_STATUS] Analyzing fund performance..."]

    @pytest.mark.asyncio
    async def test_tool_call_think(self, translator):
        """tool_call with 'think' title emits [ACTION_STATUS] with 'Thinking...'."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call",
                        "toolCallId": "tc_think",
                        "title": "Running: @arth-tools/think",
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == ["[ACTION_STATUS] Thinking..."]

    @pytest.mark.asyncio
    async def test_tool_call_knowledge_search(self, translator):
        """tool_call with 'knowledge_search' title emits [ACTION_STATUS] with 'Searching knowledge base...'."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call",
                        "toolCallId": "tc_ks",
                        "title": "Running: @arth-tools/knowledge_search",
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == ["[ACTION_STATUS] Searching knowledge base..."]


# --- Tests: tool_call_chunk ---

class TestToolCallChunk:
    """tool_call_chunk with title → [ACTION_STATUS]."""

    @pytest.mark.asyncio
    async def test_tool_call_chunk_with_title(self, translator):
        """tool_call_chunk with title emits [ACTION_STATUS]."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call_chunk",
                        "toolCallId": "tc_1",
                        "title": "Analyzing funds",
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == ["[ACTION_STATUS] Analyzing funds..."]

    @pytest.mark.asyncio
    async def test_tool_call_chunk_without_title(self, translator):
        """tool_call_chunk without title emits nothing (suppressed)."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call_chunk",
                        "toolCallId": "tc_1",
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == []


# --- Tests: tool_call_update (R7.3, R7.4) ---

class TestToolCallUpdate:
    """R7.3: tool result with ui_component → [ACTION:{component}] {json}.
    R7.4: tool_call_update with status → [ACTION_STATUS].
    """

    @pytest.mark.asyncio
    async def test_completed_with_ui_component(self, translator):
        """tool_call_update with ui_component and ui_data emits [ACTION:component]."""
        ui_data = {"fund_name": "Axis Bluechip", "cagr_5y": 14.2}
        raw_output = json.dumps({
            "agent_summary": "Axis Bluechip 5Y CAGR is 14.2%",
            "ui_component": "fund_performance_card",
            "ui_data": ui_data,
        })
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc_3",
                        "status": "completed",
                        "rawOutput": raw_output,
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert len(result) == 1
        assert result[0] == f"[ACTION:fund_performance_card] {json.dumps(ui_data)}"

    @pytest.mark.asyncio
    async def test_completed_with_ui_component_dict_output(self, translator):
        """tool_call_update with rawOutput as dict (not string) also works."""
        ui_data = {"plan": "HDFC Click2Protect", "premium": 8500}
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc_4",
                        "status": "completed",
                        "rawOutput": {
                            "agent_summary": "Found term plan",
                            "ui_component": "insurance_card",
                            "ui_data": ui_data,
                        },
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == [f"[ACTION:insurance_card] {json.dumps(ui_data)}"]

    @pytest.mark.asyncio
    async def test_completed_without_ui_component(self, translator):
        """tool_call_update completed without ui_component emits nothing (silent completion)."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc_5",
                        "status": "completed",
                        "rawOutput": json.dumps({
                            "agent_summary": "Goal created successfully",
                        }),
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == []

    @pytest.mark.asyncio
    async def test_running_status(self, translator):
        """tool_call_update with running status emits [ACTION_STATUS]."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc_6",
                        "status": "running",
                        "title": "Fetching NAV data",
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == ["[ACTION_STATUS] Fetching NAV data..."]

    @pytest.mark.asyncio
    async def test_other_status(self, translator):
        """tool_call_update with arbitrary status resolves to friendly text."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc_7",
                        "status": "Running: @arth-tools/mf_search",
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == ["[ACTION_STATUS] Searching mutual funds..."]

    @pytest.mark.asyncio
    async def test_no_status_no_output(self, translator):
        """tool_call_update with no status and no rawOutput emits nothing."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc_8",
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == []


# --- Tests: end_turn (R7.5) ---

class TestEndTurn:
    """R7.5: stopReason: end_turn → [DONE]."""

    @pytest.mark.asyncio
    async def test_end_turn_emits_done(self, translator):
        """Response with stopReason end_turn emits [DONE]."""
        events = [
            {"id": 2, "result": {"stopReason": "end_turn"}},
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == ["[DONE]"]

    @pytest.mark.asyncio
    async def test_other_stop_reason_no_done(self, translator):
        """Response with a different stopReason does not emit [DONE]."""
        events = [
            {"id": 2, "result": {"stopReason": "max_tokens"}},
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == []

    @pytest.mark.asyncio
    async def test_response_without_stop_reason(self, translator):
        """Response without stopReason (e.g. initialize response) emits nothing."""
        events = [
            {"id": 0, "result": {"protocolVersion": 1}},
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == []


# --- Tests: full sequence (R7.6) ---

class TestFullSequence:
    """R7.6: Full event sequence is parseable by existing UI parser."""

    @pytest.mark.asyncio
    async def test_realistic_tool_using_turn(self, translator):
        """A realistic tool-using turn produces correct SSE sequence."""
        ui_data = {"goals": [{"name": "Retirement", "target": 50000000}]}
        events = [
            # tool_call_chunk (streaming start)
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call_chunk",
                        "toolCallId": "tc_1",
                        "title": "goal_manage",
                    }
                },
            },
            # tool_call (full call)
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call",
                        "toolCallId": "tc_1",
                        "title": "goal_manage",
                        "rawInput": json.dumps({"action": "create", "goal_name": "Retirement"}),
                    }
                },
            },
            # tool_call_update (completed with UI)
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc_1",
                        "status": "completed",
                        "rawOutput": json.dumps({
                            "agent_summary": "Created Retirement goal targeting ₹5Cr",
                            "ui_component": "goal_card",
                            "ui_data": ui_data,
                        }),
                    }
                },
            },
            # agent_message_chunk (response text)
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": "I've created your "},
                    }
                },
            },
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": "Retirement goal."},
                    }
                },
            },
            # end_turn
            {"id": 2, "result": {"stopReason": "end_turn"}},
        ]

        result = await _collect(translator.translate(_async_iter(events)))

        assert result == [
            "[ACTION_STATUS] Updating your goals...",       # tool_call_chunk
            "[ACTION_STATUS] Updating your goals...",       # tool_call (title, no status)
            f"[ACTION:goal_card] {json.dumps(ui_data)}",  # tool_call_update with UI
            "I've created your ",                   # agent_message_chunk
            "Retirement goal.",                     # agent_message_chunk
            "[DONE]",                               # end_turn
        ]

    @pytest.mark.asyncio
    async def test_done_is_always_last(self, translator):
        """[DONE] is always the last event in the output."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": "Some text"},
                    }
                },
            },
            {"id": 2, "result": {"stopReason": "end_turn"}},
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result[-1] == "[DONE]"
        # No [DONE] before the last position
        assert "[DONE]" not in result[:-1]

    @pytest.mark.asyncio
    async def test_text_order_preserved(self, translator):
        """Text chunks appear in the output in original order."""
        chunks = ["First ", "second ", "third."]
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": chunk},
                    }
                },
            }
            for chunk in chunks
        ]
        events.append({"id": 2, "result": {"stopReason": "end_turn"}})

        result = await _collect(translator.translate(_async_iter(events)))
        text_events = [e for e in result if not e.startswith("[")]
        assert text_events == chunks


# --- Tests: ui_data stripping (R5.5) ---

class TestUiDataStripping:
    """R5.5: ui_data stripped from tool result before forwarding to model."""

    def test_strip_ui_data(self, translator):
        """strip_ui_data_from_tool_result removes ui_data and ui_component."""
        result = {
            "agent_summary": "Found 3 term plans",
            "ui_component": "insurance_card",
            "ui_data": {"plans": [1, 2, 3]},
        }
        stripped = translator.strip_ui_data_from_tool_result("tc_1", result)
        assert stripped == {"agent_summary": "Found 3 term plans"}
        assert "ui_data" not in stripped
        assert "ui_component" not in stripped

    def test_strip_preserves_other_fields(self, translator):
        """strip_ui_data_from_tool_result preserves non-UI fields."""
        result = {
            "agent_summary": "Goal created",
            "extra_field": "keep me",
            "ui_component": "goal_card",
            "ui_data": {"id": 1},
        }
        stripped = translator.strip_ui_data_from_tool_result("tc_1", result)
        assert stripped == {"agent_summary": "Goal created", "extra_field": "keep me"}

    def test_strip_no_ui_data_is_noop(self, translator):
        """strip_ui_data_from_tool_result is a no-op when no UI fields present."""
        result = {"agent_summary": "Done"}
        stripped = translator.strip_ui_data_from_tool_result("tc_1", result)
        assert stripped == {"agent_summary": "Done"}

    @pytest.mark.asyncio
    async def test_ui_payload_tracked_after_emit(self, translator):
        """After emitting [ACTION:component], the UI payload is tracked."""
        ui_data = {"fund": "Axis Bluechip"}
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc_99",
                        "status": "completed",
                        "rawOutput": json.dumps({
                            "agent_summary": "Analysis done",
                            "ui_component": "fund_card",
                            "ui_data": ui_data,
                        }),
                    }
                },
            },
        ]
        await _collect(translator.translate(_async_iter(events)))

        payload = translator.get_ui_payload("tc_99")
        assert payload is not None
        assert payload["ui_component"] == "fund_card"
        assert payload["ui_data"] == ui_data

    @pytest.mark.asyncio
    async def test_ui_data_not_leaked_to_text(self, translator):
        """ui_data content does not appear in text events fed to the model."""
        ui_data = {"secret_data": "should_not_appear_in_text"}
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc_100",
                        "status": "completed",
                        "rawOutput": json.dumps({
                            "agent_summary": "Done",
                            "ui_component": "card",
                            "ui_data": ui_data,
                        }),
                    }
                },
            },
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": "Here are the results."},
                    }
                },
            },
            {"id": 2, "result": {"stopReason": "end_turn"}},
        ]
        result = await _collect(translator.translate(_async_iter(events)))

        # Text events should not contain ui_data content
        text_events = [e for e in result if not e.startswith("[")]
        full_text = "".join(text_events)
        assert "should_not_appear_in_text" not in full_text


# --- Tests: non-session/update events ignored ---

class TestIgnoredEvents:
    """Events that are not session/update or end_turn responses are ignored."""

    @pytest.mark.asyncio
    async def test_non_session_update_ignored(self, translator):
        """Events with method != session/update are ignored."""
        events = [
            {"method": "_kiro.dev/metadata", "params": {"meteringUsage": []}},
            {"method": "session/notification", "params": {}},
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == []

    @pytest.mark.asyncio
    async def test_unknown_session_update_type_ignored(self, translator):
        """Unknown sessionUpdate types are silently ignored."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "unknown_future_event",
                        "data": "something",
                    }
                },
            },
        ]
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == []


# --- Tests: clear state ---

class TestClearState:
    """Translator state management."""

    @pytest.mark.asyncio
    async def test_clear_resets_ui_payloads(self, translator):
        """clear() removes tracked UI payloads."""
        events = [
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc_clear",
                        "status": "completed",
                        "rawOutput": json.dumps({
                            "agent_summary": "Done",
                            "ui_component": "card",
                            "ui_data": {"x": 1},
                        }),
                    }
                },
            },
        ]
        await _collect(translator.translate(_async_iter(events)))
        assert translator.get_ui_payload("tc_clear") is not None

        translator.clear()
        assert translator.get_ui_payload("tc_clear") is None


