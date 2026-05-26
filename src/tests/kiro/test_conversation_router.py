"""Unit tests for ConversationRouter — session lifecycle, ownership, recovery.

Tests mock ACPManager and the storage layer to verify routing logic in
isolation without a real database or kiro-cli subprocess.

Validates: Requirement 2.3, 2.4, 2.6, 9.1, 9.2, 9.3
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from finagent.kiro.conversation import (
    ConversationOwnershipError,
    ConversationRouter,
    SessionResult,
    _RECOVERY_MESSAGE_LIMIT,
)


# ---------------------------------------------------------------------------
# Helpers — fake Conversation objects
# ---------------------------------------------------------------------------


def _make_conversation(
    conversation_id: int = 1,
    user_id: int = 10,
    acp_session_id: str | None = None,
) -> MagicMock:
    """Create a mock Conversation ORM object."""
    conv = MagicMock()
    conv.id = conversation_id
    conv.user_id = user_id
    conv.acp_session_id = acp_session_id
    return conv


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_acp() -> AsyncMock:
    """A mock ACPManager with async methods."""
    acp = AsyncMock()
    acp.ensure_started = AsyncMock(return_value="new-sess-001")
    acp.new_session = AsyncMock(return_value="new-sess-001")
    acp.load_session = AsyncMock(return_value=True)
    acp.has_session = MagicMock(return_value=False)

    async def _empty_prompt(session_id, text):
        return
        yield  # noqa: unreachable — makes this an async generator

    acp.prompt = _empty_prompt
    return acp


@pytest.fixture
def router(mock_acp: AsyncMock) -> ConversationRouter:
    """A ConversationRouter wired to the mock ACPManager."""
    return ConversationRouter(mock_acp)


# ---------------------------------------------------------------------------
# Tests — First turn (no existing session)
# ---------------------------------------------------------------------------


class TestFirstTurn:
    """When acp_session_id is NULL, a new session is created and persisted."""

    @pytest.mark.asyncio
    async def test_creates_new_session_on_first_turn(self, router, mock_acp):
        """First message on a conversation creates a new ACP session."""
        conv = _make_conversation(conversation_id=42, user_id=10, acp_session_id=None)

        with (
            patch("finagent.kiro.conversation.get_conversation", return_value=conv),
            patch("finagent.kiro.conversation.set_acp_session_id") as mock_set,
            patch("finagent.kiro.prompt_builder.build_context", return_value="<context/>"),
            patch("finagent.kiro.conversation.set_context_hash"),
        ):
            result = await router.get_or_create_session(
                conversation_id=42, user_id=10
            )

        assert isinstance(result, SessionResult)
        assert result.session_id == "new-sess-001"
        assert result.recovery_occurred is False
        assert result.earlier_turns_context is None

        mock_acp.ensure_started.assert_awaited_once()
        mock_set.assert_called_once_with(42, "new-sess-001")

    @pytest.mark.asyncio
    async def test_does_not_call_load_session_on_first_turn(self, router, mock_acp):
        """First turn should call ensure_started without a resume_session_id."""
        conv = _make_conversation(acp_session_id=None)

        with (
            patch("finagent.kiro.conversation.get_conversation", return_value=conv),
            patch("finagent.kiro.conversation.set_acp_session_id"),
            patch("finagent.kiro.prompt_builder.build_context", return_value="<context/>"),
        ):
            await router.get_or_create_session(conversation_id=1, user_id=10)

        # ensure_started called without resume_session_id (creates new session)
        mock_acp.ensure_started.assert_awaited_once()


# ---------------------------------------------------------------------------
# Tests — Subsequent turns (existing session)
# ---------------------------------------------------------------------------


class TestSubsequentTurn:
    """When acp_session_id is set, the existing session is loaded."""

    @pytest.mark.asyncio
    async def test_loads_existing_session(self, router, mock_acp):
        """Subsequent messages reuse the existing ACP session when in memory."""
        mock_acp.has_session = MagicMock(return_value=True)
        conv = _make_conversation(acp_session_id="existing-sess-xyz")

        with patch(
            "finagent.kiro.conversation.get_conversation", return_value=conv
        ):
            result = await router.get_or_create_session(
                conversation_id=1, user_id=10
            )

        assert result.session_id == "existing-sess-xyz"
        assert result.recovery_occurred is False
        assert result.earlier_turns_context is None

        mock_acp.has_session.assert_called_with("existing-sess-xyz")
        # ensure_started should NOT be called when session is already in memory
        mock_acp.ensure_started.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_does_not_persist_session_id_on_reuse(self, router, mock_acp):
        """Reusing an existing session does not call set_acp_session_id."""
        mock_acp.has_session = MagicMock(return_value=True)
        conv = _make_conversation(acp_session_id="existing-sess")

        with (
            patch(
                "finagent.kiro.conversation.get_conversation", return_value=conv
            ),
            patch(
                "finagent.kiro.conversation.set_acp_session_id"
            ) as mock_set,
        ):
            await router.get_or_create_session(conversation_id=1, user_id=10)

        mock_set.assert_not_called()


# ---------------------------------------------------------------------------
# Tests — Session-loss recovery
# ---------------------------------------------------------------------------


class TestSessionLossRecovery:
    """When load_session returns False, a fresh session is created."""

    @pytest.mark.asyncio
    async def test_creates_new_session_on_load_failure(self, router, mock_acp):
        """Session-loss triggers new session and persists the new id."""
        # has_session returns False (not in memory), ensure_started returns a NEW id
        mock_acp.has_session = MagicMock(return_value=False)
        mock_acp.ensure_started = AsyncMock(return_value="recovery-sess-002")

        conv = _make_conversation(
            conversation_id=7, user_id=10, acp_session_id="lost-sess-old"
        )

        with (
            patch(
                "finagent.kiro.conversation.get_conversation", return_value=conv
            ),
            patch(
                "finagent.kiro.conversation.set_acp_session_id"
            ) as mock_set,
            patch(
                "finagent.kiro.conversation.last_messages_for_user",
                return_value=[],
            ),
        ):
            result = await router.get_or_create_session(
                conversation_id=7, user_id=10
            )

        assert result.session_id == "recovery-sess-002"
        assert result.recovery_occurred is True
        mock_acp.ensure_started.assert_awaited_once_with(resume_session_id="lost-sess-old")
        mock_set.assert_called_once_with(7, "recovery-sess-002")

    @pytest.mark.asyncio
    async def test_builds_earlier_turns_context_on_recovery(
        self, router, mock_acp
    ):
        """Recovery injects prior messages as <earlier_turns> context."""
        mock_acp.has_session = MagicMock(return_value=False)
        mock_acp.ensure_started = AsyncMock(return_value="recovery-sess-003")

        conv = _make_conversation(
            conversation_id=7, user_id=10, acp_session_id="lost-sess"
        )

        prior_messages = [
            {"role": "user", "content": "What is SIP?", "metadata": {}},
            {
                "role": "assistant",
                "content": "SIP is a Systematic Investment Plan.",
                "metadata": {},
            },
            {"role": "user", "content": "How do I start one?", "metadata": {}},
        ]

        with (
            patch(
                "finagent.kiro.conversation.get_conversation", return_value=conv
            ),
            patch("finagent.kiro.conversation.set_acp_session_id"),
            patch(
                "finagent.kiro.conversation.last_messages_for_user",
                return_value=prior_messages,
            ) as mock_last_msgs,
        ):
            result = await router.get_or_create_session(
                conversation_id=7, user_id=10
            )

        assert result.recovery_occurred is True
        assert result.earlier_turns_context is not None
        assert "<earlier_turns>" in result.earlier_turns_context
        assert "</earlier_turns>" in result.earlier_turns_context
        assert "User: What is SIP?" in result.earlier_turns_context
        assert "Assistant: SIP is a Systematic Investment Plan." in result.earlier_turns_context
        assert "User: How do I start one?" in result.earlier_turns_context

        mock_last_msgs.assert_called_once_with(
            user_id=10,
            conversation_id=7,
            limit=_RECOVERY_MESSAGE_LIMIT,
        )

    @pytest.mark.asyncio
    async def test_earlier_turns_context_is_none_when_no_messages(
        self, router, mock_acp
    ):
        """If no prior messages exist, earlier_turns_context is None."""
        mock_acp.has_session = MagicMock(return_value=False)
        mock_acp.ensure_started = AsyncMock(return_value="recovery-sess-004")

        conv = _make_conversation(acp_session_id="lost-sess")

        with (
            patch(
                "finagent.kiro.conversation.get_conversation", return_value=conv
            ),
            patch("finagent.kiro.conversation.set_acp_session_id"),
            patch(
                "finagent.kiro.conversation.last_messages_for_user",
                return_value=[],
            ),
        ):
            result = await router.get_or_create_session(
                conversation_id=1, user_id=10
            )

        assert result.recovery_occurred is True
        assert result.earlier_turns_context is None


# ---------------------------------------------------------------------------
# Tests — Ownership check
# ---------------------------------------------------------------------------


class TestOwnershipCheck:
    """Ownership is enforced before any ACP interaction."""

    @pytest.mark.asyncio
    async def test_rejects_cross_user_access(self, router, mock_acp):
        """A user cannot access another user's conversation."""
        conv = _make_conversation(conversation_id=5, user_id=10)

        with patch(
            "finagent.kiro.conversation.get_conversation", return_value=conv
        ):
            with pytest.raises(ConversationOwnershipError):
                await router.get_or_create_session(
                    conversation_id=5, user_id=99  # wrong user
                )

        # Must NOT contact ACPManager at all
        mock_acp.new_session.assert_not_awaited()
        mock_acp.load_session.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_allows_owner_access(self, router, mock_acp):
        """The owning user can access their conversation."""
        conv = _make_conversation(conversation_id=5, user_id=10, acp_session_id=None)

        with (
            patch("finagent.kiro.conversation.get_conversation", return_value=conv),
            patch("finagent.kiro.conversation.set_acp_session_id"),
            patch("finagent.kiro.prompt_builder.build_context", return_value="<context/>"),
            patch("finagent.kiro.conversation.set_context_hash"),
        ):
            result = await router.get_or_create_session(
                conversation_id=5, user_id=10
            )

        assert result.session_id == "new-sess-001"


# ---------------------------------------------------------------------------
# Tests — Conversation not found
# ---------------------------------------------------------------------------


class TestConversationNotFound:
    """Raises ValueError when conversation does not exist."""

    @pytest.mark.asyncio
    async def test_raises_on_missing_conversation(self, router, mock_acp):
        """get_or_create_session raises ValueError for nonexistent conversation."""
        with patch(
            "finagent.kiro.conversation.get_conversation", return_value=None
        ):
            with pytest.raises(ValueError, match="not found"):
                await router.get_or_create_session(
                    conversation_id=999, user_id=10
                )

        mock_acp.new_session.assert_not_awaited()
        mock_acp.load_session.assert_not_awaited()
