"""Property-based tests for EventTranslator ordering invariant.

Property 2: Event translator ordering invariant
- For arbitrary valid sequences of ACP events ending in an end_turn result:
  (a) the output ends with [DONE],
  (b) every agent_message_chunk text appears in the SSE output in the original order,
  (c) no [DONE] appears before the final position.

Validates: Requirement 14.2, 7.5, 7.6
"""

from __future__ import annotations

import json

import pytest
from hypothesis import given, settings, assume
from hypothesis import strategies as st

from finagent.agent.event_translator import EventTranslator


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


# --- Strategies ---

# Generate non-empty text for agent_message_chunk events.
# Avoid empty strings (they are filtered out by the translator) and avoid
# the literal "[DONE]" substring in text to keep assertions clean.
_chunk_text_st = st.text(
    alphabet=st.characters(
        whitelist_categories=("L", "N", "P", "Z"),
        blacklist_characters="\x00[",
    ),
    min_size=1,
    max_size=50,
).filter(lambda t: "[DONE]" not in t and t.strip() != "" and not t.startswith("["))


# Tool call IDs
_tool_call_id_st = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyz0123456789_",
    min_size=3,
    max_size=12,
).map(lambda s: f"tc_{s}")

# Tool titles
_tool_title_st = st.sampled_from([
    "goal_manage",
    "mf_analyze",
    "profile_collect",
    "insurance_search",
    "Analyzing funds",
    "Creating goal",
    "Searching plans",
])

# UI component names
_ui_component_st = st.sampled_from([
    "fund_performance_card",
    "goal_card",
    "insurance_card",
    "profile_card",
])


def _make_agent_message_chunk(text: str) -> dict:
    """Create an agent_message_chunk ACP event."""
    return {
        "method": "session/update",
        "params": {
            "update": {
                "sessionUpdate": "agent_message_chunk",
                "content": {"type": "text", "text": text},
            }
        },
    }


def _make_tool_call(tool_call_id: str, title: str) -> dict:
    """Create a tool_call ACP event."""
    return {
        "method": "session/update",
        "params": {
            "update": {
                "sessionUpdate": "tool_call",
                "toolCallId": tool_call_id,
                "title": title,
                "rawInput": json.dumps({"action": "create"}),
            }
        },
    }


def _make_tool_call_chunk(tool_call_id: str, title: str) -> dict:
    """Create a tool_call_chunk ACP event."""
    return {
        "method": "session/update",
        "params": {
            "update": {
                "sessionUpdate": "tool_call_chunk",
                "toolCallId": tool_call_id,
                "title": title,
            }
        },
    }


@st.composite
def _make_tool_call_update(draw, tool_call_id: str | None = None) -> dict:
    """Create a tool_call_update ACP event (completed, with or without UI)."""
    if tool_call_id is None:
        tool_call_id = draw(_tool_call_id_st)

    has_ui = draw(st.booleans())
    if has_ui:
        ui_component = draw(_ui_component_st)
        ui_data = {"key": draw(st.text(min_size=1, max_size=10, alphabet="abcdef"))}
        raw_output = json.dumps({
            "agent_summary": "Operation completed",
            "ui_component": ui_component,
            "ui_data": ui_data,
        })
    else:
        raw_output = json.dumps({"agent_summary": "Done"})

    return {
        "method": "session/update",
        "params": {
            "update": {
                "sessionUpdate": "tool_call_update",
                "toolCallId": tool_call_id,
                "status": "completed",
                "rawOutput": raw_output,
            }
        },
    }


def _make_end_turn() -> dict:
    """Create an end_turn response event."""
    return {"id": 2, "result": {"stopReason": "end_turn"}}


def _make_metadata_event() -> dict:
    """Create a _kiro.dev/metadata event (should be ignored)."""
    return {
        "method": "_kiro.dev/metadata",
        "params": {"meteringUsage": [], "turnDurationMs": 1234},
    }


# --- Composite strategy: valid ACP event sequence ending in end_turn ---


@st.composite
def valid_acp_event_sequence(draw):
    """Generate a valid sequence of ACP events ending with end_turn.

    The sequence may contain:
    - 0 or more agent_message_chunk events (with non-empty text)
    - 0 or more tool_call / tool_call_chunk / tool_call_update events
    - 0 or more metadata events (ignored by translator)
    - Exactly one end_turn event at the end

    Returns a tuple of (events_list, expected_chunk_texts) where
    expected_chunk_texts is the list of text strings from agent_message_chunk
    events in their original order.
    """
    events: list[dict] = []
    chunk_texts: list[str] = []

    # Generate a sequence of mixed events
    num_segments = draw(st.integers(min_value=0, max_value=5))

    for _ in range(num_segments):
        segment_type = draw(st.sampled_from([
            "chunks",
            "tool_sequence",
            "metadata",
        ]))

        if segment_type == "chunks":
            # Generate 1-5 agent_message_chunk events
            num_chunks = draw(st.integers(min_value=1, max_value=5))
            for _ in range(num_chunks):
                text = draw(_chunk_text_st)
                events.append(_make_agent_message_chunk(text))
                chunk_texts.append(text)

        elif segment_type == "tool_sequence":
            # Generate a tool call sequence: chunk -> call -> update
            tool_id = draw(_tool_call_id_st)
            title = draw(_tool_title_st)

            # Optionally include tool_call_chunk
            if draw(st.booleans()):
                events.append(_make_tool_call_chunk(tool_id, title))

            # tool_call
            events.append(_make_tool_call(tool_id, title))

            # tool_call_update (completed)
            update_event = draw(_make_tool_call_update(tool_call_id=tool_id))
            events.append(update_event)

        elif segment_type == "metadata":
            # Metadata events are ignored by the translator
            events.append(_make_metadata_event())

    # Always end with end_turn
    events.append(_make_end_turn())

    return events, chunk_texts


# --- Property Tests ---


class TestEventTranslatorOrderingProperty:
    """Property 2: Event translator preserves order and ends with [DONE]."""

    @given(data=valid_acp_event_sequence())
    @settings(max_examples=200)
    @pytest.mark.asyncio
    async def test_output_ends_with_done(self, data: tuple) -> None:
        """(a) The output always ends with [DONE] for any valid event sequence
        ending in end_turn."""
        events, _ = data
        translator = EventTranslator()
        result = await _collect(translator.translate(_async_iter(events)))

        # The output must be non-empty (at minimum [DONE])
        assert len(result) >= 1
        # Last event must be [DONE]
        assert result[-1] == "[DONE]"

    @given(data=valid_acp_event_sequence())
    @settings(max_examples=200)
    @pytest.mark.asyncio
    async def test_chunk_texts_appear_in_order(self, data: tuple) -> None:
        """(b) Every agent_message_chunk text appears in the SSE output in the
        original order."""
        events, chunk_texts = data
        translator = EventTranslator()
        result = await _collect(translator.translate(_async_iter(events)))

        # Extract text events from the output (those that don't start with "[")
        text_events = [e for e in result if not e.startswith("[")]

        # Every chunk text must appear in the output in order
        assert text_events == chunk_texts

    @given(data=valid_acp_event_sequence())
    @settings(max_examples=200)
    @pytest.mark.asyncio
    async def test_no_done_before_final_position(self, data: tuple) -> None:
        """(c) No [DONE] appears before the final position in the output."""
        events, _ = data
        translator = EventTranslator()
        result = await _collect(translator.translate(_async_iter(events)))

        # [DONE] must only appear at the very last position
        done_positions = [i for i, e in enumerate(result) if e == "[DONE]"]
        assert len(done_positions) == 1
        assert done_positions[0] == len(result) - 1

    @given(data=valid_acp_event_sequence())
    @settings(max_examples=200)
    @pytest.mark.asyncio
    async def test_all_three_properties_combined(self, data: tuple) -> None:
        """Combined assertion: ends with [DONE], text order preserved, no early [DONE]."""
        events, chunk_texts = data
        translator = EventTranslator()
        result = await _collect(translator.translate(_async_iter(events)))

        # (a) Output ends with [DONE]
        assert len(result) >= 1
        assert result[-1] == "[DONE]"

        # (b) Text chunks appear in original order
        text_events = [e for e in result if not e.startswith("[")]
        assert text_events == chunk_texts

        # (c) No [DONE] before the final position
        assert "[DONE]" not in result[:-1]


# --- Additional edge-case properties ---


class TestEventTranslatorEdgeCaseProperties:
    """Edge-case properties for the event translator."""

    @given(num_chunks=st.integers(min_value=1, max_value=20))
    @settings(max_examples=50)
    @pytest.mark.asyncio
    async def test_many_chunks_all_preserved(self, num_chunks: int) -> None:
        """With N agent_message_chunk events, exactly N text events appear in output."""
        texts = [f"chunk_{i}" for i in range(num_chunks)]
        events = [_make_agent_message_chunk(t) for t in texts]
        events.append(_make_end_turn())

        translator = EventTranslator()
        result = await _collect(translator.translate(_async_iter(events)))

        text_events = [e for e in result if not e.startswith("[")]
        assert len(text_events) == num_chunks
        assert text_events == texts

    @pytest.mark.asyncio
    async def test_empty_sequence_only_end_turn(self) -> None:
        """A sequence with only end_turn produces exactly [DONE]."""
        events = [_make_end_turn()]
        translator = EventTranslator()
        result = await _collect(translator.translate(_async_iter(events)))
        assert result == ["[DONE]"]

    @given(
        num_tools=st.integers(min_value=1, max_value=5),
        num_chunks=st.integers(min_value=1, max_value=5),
    )
    @settings(max_examples=50)
    @pytest.mark.asyncio
    async def test_tools_then_chunks_order(
        self, num_tools: int, num_chunks: int
    ) -> None:
        """Tool events followed by text chunks: text chunks appear after tool events
        and before [DONE], in order."""
        events: list[dict] = []

        # Tool events first
        for i in range(num_tools):
            tool_id = f"tc_tool_{i}"
            events.append(_make_tool_call(tool_id, "some_tool"))
            events.append({
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": tool_id,
                        "status": "completed",
                        "rawOutput": json.dumps({"agent_summary": "Done"}),
                    }
                },
            })

        # Then text chunks
        texts = [f"text_{i}" for i in range(num_chunks)]
        for t in texts:
            events.append(_make_agent_message_chunk(t))

        events.append(_make_end_turn())

        translator = EventTranslator()
        result = await _collect(translator.translate(_async_iter(events)))

        # Text events are in order
        text_events = [e for e in result if not e.startswith("[")]
        assert text_events == texts

        # [DONE] is last
        assert result[-1] == "[DONE]"
        assert "[DONE]" not in result[:-1]
