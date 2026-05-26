"""Unit tests for context hash dirty-check in _acp_turn.

Verifies:
- On first turn after session creation, hash matches → only "User: {text}" sent
- When context changes (new hash), fresh context block is prepended
- Hash is updated in DB after context refresh
"""
from __future__ import annotations

import hashlib
from unittest.mock import AsyncMock, MagicMock, patch, call

import pytest

CONTEXT_BLOCK = "<system>You are Arth.</system>\n<context><profile>{}</profile></context>"
USER_QUERY = "What are my holdings?"


def _make_conv(context_hash=None, acp_session_id="sess-001"):
    conv = MagicMock()
    conv.acp_session_id = acp_session_id
    conv.context_hash = context_hash
    return conv


def _make_session_result(session_id="sess-001", recovery_occurred=False):
    from finagent.kiro.conversation import SessionResult
    return SessionResult(session_id=session_id, recovery_occurred=recovery_occurred)


# ---------------------------------------------------------------------------
# Helpers to run _acp_turn and collect prompts sent to ACPManager
# ---------------------------------------------------------------------------

async def _run_turn(user_id, query, conversation_id, context_block, stored_hash):
    """Run _acp_turn with mocked dependencies, return list of prompts sent."""
    from finagent.api.chat import _acp_turn

    prompts_sent = []

    async def fake_prompt(session_id, text):
        prompts_sent.append(text)
        return
        yield  # async generator

    mock_mgr = MagicMock()
    mock_mgr.prompt = fake_prompt

    mock_router = AsyncMock()
    mock_router.get_or_create_session = AsyncMock(
        return_value=_make_session_result()
    )

    conv = _make_conv(context_hash=stored_hash)

    with (
        patch("finagent.api.chat._get_acp_manager", return_value=mock_mgr),
        patch("finagent.api.chat._get_conversation_router", return_value=mock_router),
        patch("finagent.kiro.prompt_builder.build_context", return_value=context_block),
        patch("finagent.storage.conversation_ops.get_conversation", return_value=conv),
        patch("finagent.storage.conversation_ops.set_context_hash") as mock_set_hash,
        patch("finagent.storage.message_ops.save_message"),
        patch("finagent.storage.message_ops.get_active_conversation", return_value=conversation_id),
    ):
        async for _ in _acp_turn(user_id, query, conversation_id):
            pass

    return prompts_sent, mock_set_hash


class TestContextHashDirtyCheck:

    @pytest.mark.asyncio
    async def test_no_reprime_when_hash_matches(self):
        """When stored hash matches current context, only User: text is sent."""
        current_hash = hashlib.sha1(CONTEXT_BLOCK.encode()).hexdigest()
        prompts, mock_set_hash = await _run_turn(
            user_id=1, query=USER_QUERY, conversation_id=1,
            context_block=CONTEXT_BLOCK, stored_hash=current_hash,
        )
        assert len(prompts) == 1
        assert prompts[0] == f"User: {USER_QUERY}"
        mock_set_hash.assert_not_called()

    @pytest.mark.asyncio
    async def test_reprime_when_hash_differs(self):
        """When stored hash differs, fresh context is prepended and hash updated."""
        stale_hash = "000000"  # doesn't match current context
        prompts, mock_set_hash = await _run_turn(
            user_id=1, query=USER_QUERY, conversation_id=1,
            context_block=CONTEXT_BLOCK, stored_hash=stale_hash,
        )
        assert len(prompts) == 1
        assert CONTEXT_BLOCK in prompts[0]
        assert f"User: {USER_QUERY}" in prompts[0]
        # Hash should be updated to the new value
        new_hash = hashlib.sha1(CONTEXT_BLOCK.encode()).hexdigest()
        mock_set_hash.assert_called_once_with(1, new_hash)

    @pytest.mark.asyncio
    async def test_reprime_when_no_hash_stored(self):
        """When context_hash is None (new session), context is prepended."""
        prompts, mock_set_hash = await _run_turn(
            user_id=1, query=USER_QUERY, conversation_id=1,
            context_block=CONTEXT_BLOCK, stored_hash=None,
        )
        assert len(prompts) == 1
        assert CONTEXT_BLOCK in prompts[0]
        mock_set_hash.assert_called_once()


class TestContextChangeMidConversation:
    """Simulate a real conversation where context changes between turns."""

    @pytest.mark.asyncio
    async def test_context_change_detected_and_prepended(self):
        """
        Simulate 3 turns:
          Turn 1: context_A, no stored hash → context_A prepended, hash_A stored
          Turn 2: context_A, hash_A stored  → only User: text (cache hit)
          Turn 3: context_B (user uploaded CAS), hash_A stored → context_B prepended, hash_B stored
        """
        context_a = "<system>Arth</system>\n<context><profile>{\"age\": 28}</profile></context>"
        context_b = "<system>Arth</system>\n<context><profile>{\"age\": 28, \"holdings\": [{\"scheme\": \"Parag Parikh\"}]}</profile></context>"
        hash_a = hashlib.sha1(context_a.encode()).hexdigest()
        hash_b = hashlib.sha1(context_b.encode()).hexdigest()

        # Turn 1: no hash stored → context_A prepended
        prompts1, set_hash1 = await _run_turn(1, "Hello", 1, context_a, stored_hash=None)
        assert context_a in prompts1[0]
        assert "User: Hello" in prompts1[0]
        set_hash1.assert_called_once_with(1, hash_a)

        # Turn 2: hash_A stored, context still A → only user text
        prompts2, set_hash2 = await _run_turn(1, "What is my XIRR?", 1, context_a, stored_hash=hash_a)
        assert prompts2[0] == "User: What is my XIRR?"
        set_hash2.assert_not_called()

        # Turn 3: user uploaded CAS → context_B, hash_A stored → reprime
        prompts3, set_hash3 = await _run_turn(1, "Now show my holdings", 1, context_b, stored_hash=hash_a)
        assert context_b in prompts3[0]
        assert "User: Now show my holdings" in prompts3[0]
        # Context B comes BEFORE the user message
        assert prompts3[0].index(context_b) < prompts3[0].index("User: Now show my holdings")
        set_hash3.assert_called_once_with(1, hash_b)
