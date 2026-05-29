"""Unit tests for conversation_ops and message_ops modules.

Validates:
  - Requirement 2.1: Multiple non-archived conversations per user
  - Requirement 2.2: Conversation creation with acp_session_id initially unset
  - Requirement 2.5: Conversation isolation (messages don't leak across conversations)
  - Requirement 2.6: Ownership scoping (user only sees their own conversations)
  - Requirement 2.7: Archive sets archived_at and excludes from default list
  - Requirement 3.1: Message persistence keyed by conversation_id
  - Requirement 3.2: Assistant message persistence on end_turn
  - Requirement 3.4: All access through storage layer (ORM, no raw SQL)

Uses the shared test_db fixture from conftest.py which provides a fresh
in-memory SQLite database for each test.
"""
import time

import pytest

from finagent.storage.conversation_ops import (
    create_conversation,
    list_conversations,
    get_conversation,
    set_acp_session_id,
    archive_conversation,
    touch_conversation,
)
from finagent.storage.message_ops import (
    save_message,
    load_messages,
    last_messages_for_user,
    get_active_conversation,
    clear_messages,
)
from finagent.storage.database import get_session
from finagent.storage.models import User


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _create_user(google_id: str) -> int:
    """Create a test user and return its id."""
    with get_session() as s:
        u = User(google_id=google_id, email=f"{google_id}@test.com", name="Test")
        s.add(u)
        s.commit()
        s.refresh(u)
        return u.id


# ===========================================================================
# conversation_ops tests
# ===========================================================================


class TestCreateConversation:
    """create_conversation: insert a new conversation row."""

    def test_creates_with_title(self):
        uid = _create_user("create-conv-1")
        conv = create_conversation(uid, title="Insurance research")

        assert conv.id is not None
        assert conv.user_id == uid
        assert conv.title == "Insurance research"
        assert conv.acp_session_id is None  # R2.2: initially unset
        assert conv.created_at is not None
        assert conv.last_message_at is None
        assert conv.archived_at is None

    def test_creates_without_title(self):
        uid = _create_user("create-conv-2")
        conv = create_conversation(uid)

        assert conv.id is not None
        assert conv.title is None

    def test_multiple_conversations_per_user(self):
        """R2.1: A user can own multiple non-archived conversations."""
        uid = _create_user("create-conv-3")
        c1 = create_conversation(uid, title="Thread A")
        c2 = create_conversation(uid, title="Thread B")
        c3 = create_conversation(uid, title="Thread C")

        assert c1.id != c2.id != c3.id
        convs = list_conversations(uid)
        assert len(convs) == 3


class TestListConversations:
    """list_conversations: list conversations for a user."""

    def test_empty_list_for_new_user(self):
        uid = _create_user("list-conv-1")
        convs = list_conversations(uid)
        assert convs == []

    def test_returns_only_own_conversations(self):
        """R2.6: Ownership scoping — user only sees their own."""
        uid1 = _create_user("list-conv-2a")
        uid2 = _create_user("list-conv-2b")

        create_conversation(uid1, title="User 1 thread")
        create_conversation(uid2, title="User 2 thread")

        convs1 = list_conversations(uid1)
        convs2 = list_conversations(uid2)

        assert len(convs1) == 1
        assert convs1[0].title == "User 1 thread"
        assert len(convs2) == 1
        assert convs2[0].title == "User 2 thread"

    def test_excludes_archived_by_default(self):
        """R2.7: Archived conversations excluded from default list."""
        uid = _create_user("list-conv-3")
        c1 = create_conversation(uid, title="Active")
        c2 = create_conversation(uid, title="Archived")

        archive_conversation(c2.id)

        convs = list_conversations(uid)
        assert len(convs) == 1
        assert convs[0].title == "Active"

    def test_includes_archived_when_requested(self):
        uid = _create_user("list-conv-4")
        c1 = create_conversation(uid, title="Active")
        c2 = create_conversation(uid, title="Archived")

        archive_conversation(c2.id)

        convs = list_conversations(uid, include_archived=True)
        assert len(convs) == 2
        titles = {c.title for c in convs}
        assert titles == {"Active", "Archived"}

    def test_ordered_by_last_message_at_desc(self):
        uid = _create_user("list-conv-5")
        c1 = create_conversation(uid, title="Old")
        c2 = create_conversation(uid, title="New")

        # Touch c1 first, then c2 — c2 should appear first in list
        touch_conversation(c1.id)
        # Small delay to ensure different timestamps
        time.sleep(0.01)
        touch_conversation(c2.id)

        convs = list_conversations(uid)
        assert convs[0].title == "New"
        assert convs[1].title == "Old"


class TestGetConversation:
    """get_conversation: fetch a single conversation by id."""

    def test_returns_conversation(self):
        uid = _create_user("get-conv-1")
        created = create_conversation(uid, title="Fetch me")

        fetched = get_conversation(created.id)
        assert fetched is not None
        assert fetched.id == created.id
        assert fetched.title == "Fetch me"
        assert fetched.user_id == uid

    def test_returns_none_for_nonexistent(self):
        result = get_conversation(99999)
        assert result is None


class TestSetAcpSessionId:
    """set_acp_session_id: bind an ACP session to a conversation."""

    def test_sets_session_id(self):
        uid = _create_user("acp-sess-1")
        conv = create_conversation(uid)
        assert conv.acp_session_id is None

        set_acp_session_id(conv.id, "session-uuid-abc123")

        updated = get_conversation(conv.id)
        assert updated.acp_session_id == "session-uuid-abc123"

    def test_overwrites_existing_session_id(self):
        """Session-loss recovery: new session replaces old."""
        uid = _create_user("acp-sess-2")
        conv = create_conversation(uid)

        set_acp_session_id(conv.id, "old-session")
        set_acp_session_id(conv.id, "new-session")

        updated = get_conversation(conv.id)
        assert updated.acp_session_id == "new-session"

    def test_raises_for_nonexistent_conversation(self):
        with pytest.raises(ValueError, match="not found"):
            set_acp_session_id(99999, "orphan-session")


class TestArchiveConversation:
    """archive_conversation: soft-delete by setting archived_at."""

    def test_sets_archived_at(self):
        uid = _create_user("archive-1")
        conv = create_conversation(uid, title="To archive")

        archive_conversation(conv.id)

        updated = get_conversation(conv.id)
        assert updated.archived_at is not None

    def test_archived_excluded_from_default_list(self):
        """R2.7: archived conversations excluded from default list."""
        uid = _create_user("archive-2")
        c1 = create_conversation(uid, title="Keep")
        c2 = create_conversation(uid, title="Archive")

        archive_conversation(c2.id)

        convs = list_conversations(uid)
        assert len(convs) == 1
        assert convs[0].id == c1.id

    def test_raises_for_nonexistent_conversation(self):
        with pytest.raises(ValueError, match="not found"):
            archive_conversation(99999)


class TestTouchConversation:
    """touch_conversation: update last_message_at to now."""

    def test_sets_last_message_at(self):
        uid = _create_user("touch-1")
        conv = create_conversation(uid)
        assert conv.last_message_at is None

        touch_conversation(conv.id)

        updated = get_conversation(conv.id)
        assert updated.last_message_at is not None

    def test_raises_for_nonexistent_conversation(self):
        with pytest.raises(ValueError, match="not found"):
            touch_conversation(99999)


# ===========================================================================
# message_ops tests
# ===========================================================================


class TestSaveMessage:
    """save_message: persist a message to a conversation."""

    def test_basic_save(self):
        uid = _create_user("save-msg-1")
        conv = create_conversation(uid)

        msg_id = save_message(conv.id, "user", "Hello")
        assert msg_id > 0

    def test_save_with_metadata(self):
        uid = _create_user("save-msg-2")
        conv = create_conversation(uid)

        msg_id = save_message(conv.id, "assistant", "Reply", {"tool": "mf_analyze"})
        msgs = load_messages(conv.id)
        assert msgs[0]["metadata"] == {"tool": "mf_analyze"}

    def test_save_touches_conversation(self):
        """save_message updates conversation's last_message_at."""
        uid = _create_user("save-msg-3")
        conv = create_conversation(uid)
        assert conv.last_message_at is None

        save_message(conv.id, "user", "Trigger touch")

        updated = get_conversation(conv.id)
        assert updated.last_message_at is not None

    def test_raises_for_nonexistent_conversation(self):
        with pytest.raises(ValueError, match="not found"):
            save_message(99999, "user", "Orphan")


class TestLoadMessages:
    """load_messages: load messages for a conversation in chronological order."""

    def test_chronological_order(self):
        """R3.1: Messages returned in chronological order."""
        uid = _create_user("load-msg-1")
        conv = create_conversation(uid)

        save_message(conv.id, "user", "First")
        save_message(conv.id, "assistant", "Second")
        save_message(conv.id, "user", "Third")

        msgs = load_messages(conv.id)
        assert [m["content"] for m in msgs] == ["First", "Second", "Third"]
        assert [m["role"] for m in msgs] == ["user", "assistant", "user"]

    def test_respects_limit(self):
        uid = _create_user("load-msg-2")
        conv = create_conversation(uid)

        for i in range(10):
            save_message(conv.id, "user", f"Msg {i}")

        msgs = load_messages(conv.id, limit=3)
        assert len(msgs) == 3
        # First 3 chronologically
        assert msgs[0]["content"] == "Msg 0"
        assert msgs[2]["content"] == "Msg 2"

    def test_empty_conversation(self):
        uid = _create_user("load-msg-3")
        conv = create_conversation(uid)

        msgs = load_messages(conv.id)
        assert msgs == []

    def test_isolation_between_conversations(self):
        """R2.5: Messages in one conversation never appear in another."""
        uid = _create_user("load-msg-4")
        conv1 = create_conversation(uid, title="Thread A")
        conv2 = create_conversation(uid, title="Thread B")

        save_message(conv1.id, "user", "In thread A")
        save_message(conv2.id, "user", "In thread B")

        msgs1 = load_messages(conv1.id)
        msgs2 = load_messages(conv2.id)

        assert len(msgs1) == 1
        assert msgs1[0]["content"] == "In thread A"
        assert len(msgs2) == 1
        assert msgs2[0]["content"] == "In thread B"


class TestLastMessagesForUser:
    """last_messages_for_user: recent messages for session-loss recovery."""

    def test_returns_last_n_in_chronological_order(self):
        uid = _create_user("last-msg-1")
        conv = create_conversation(uid)

        for i in range(5):
            save_message(conv.id, "user" if i % 2 == 0 else "assistant", f"Msg {i}")

        last = last_messages_for_user(uid, conv.id, limit=3)
        assert len(last) == 3
        # Last 3 messages in chronological order
        assert last[0]["content"] == "Msg 2"
        assert last[1]["content"] == "Msg 3"
        assert last[2]["content"] == "Msg 4"

    def test_returns_all_when_fewer_than_limit(self):
        uid = _create_user("last-msg-2")
        conv = create_conversation(uid)

        save_message(conv.id, "user", "Only one")

        last = last_messages_for_user(uid, conv.id, limit=100)
        assert len(last) == 1
        assert last[0]["content"] == "Only one"

    def test_scoped_to_conversation(self):
        """Only returns messages from the specified conversation."""
        uid = _create_user("last-msg-3")
        conv1 = create_conversation(uid, title="A")
        conv2 = create_conversation(uid, title="B")

        save_message(conv1.id, "user", "In A")
        save_message(conv2.id, "user", "In B")

        last = last_messages_for_user(uid, conv1.id, limit=10)
        assert len(last) == 1
        assert last[0]["content"] == "In A"


class TestGetActiveConversation:
    """get_active_conversation: temporary helper for legacy regex path."""

    def test_creates_default_when_none_exists(self):
        uid = _create_user("active-1")
        conv_id = get_active_conversation(uid)
        assert conv_id > 0

        # Verify it created a conversation
        conv = get_conversation(conv_id)
        assert conv is not None
        assert conv.user_id == uid
        assert conv.title == "Default"

    def test_returns_existing_non_archived(self):
        uid = _create_user("active-2")
        existing = create_conversation(uid, title="My thread")

        conv_id = get_active_conversation(uid)
        assert conv_id == existing.id

    def test_idempotent_no_duplicate_creation(self):
        uid = _create_user("active-3")
        id1 = get_active_conversation(uid)
        id2 = get_active_conversation(uid)
        assert id1 == id2

        # Only one conversation should exist
        convs = list_conversations(uid)
        assert len(convs) == 1

    def test_returns_most_recently_active(self):
        uid = _create_user("active-4")
        c1 = create_conversation(uid, title="Old")
        c2 = create_conversation(uid, title="Recent")

        # Make c2 the most recently active
        save_message(c2.id, "user", "Activity")

        conv_id = get_active_conversation(uid)
        assert conv_id == c2.id

    def test_skips_archived_conversations(self):
        uid = _create_user("active-5")
        c1 = create_conversation(uid, title="Archived")
        c2 = create_conversation(uid, title="Active")

        archive_conversation(c1.id)

        conv_id = get_active_conversation(uid)
        assert conv_id == c2.id

    def test_creates_new_when_all_archived(self):
        uid = _create_user("active-6")
        c1 = create_conversation(uid, title="Archived")
        archive_conversation(c1.id)

        conv_id = get_active_conversation(uid)
        # Should create a new default, not return the archived one
        assert conv_id != c1.id
        conv = get_conversation(conv_id)
        assert conv.title == "Default"


class TestClearMessages:
    """clear_messages: delete all messages for a user (legacy compat)."""

    def test_clears_all_user_messages(self):
        uid = _create_user("clear-1")
        conv = create_conversation(uid)

        save_message(conv.id, "user", "Msg 1")
        save_message(conv.id, "assistant", "Msg 2")

        clear_messages(uid)

        msgs = load_messages(conv.id)
        assert msgs == []

    def test_does_not_affect_other_users(self):
        uid1 = _create_user("clear-2a")
        uid2 = _create_user("clear-2b")
        conv1 = create_conversation(uid1)
        conv2 = create_conversation(uid2)

        save_message(conv1.id, "user", "User 1 msg")
        save_message(conv2.id, "user", "User 2 msg")

        clear_messages(uid1)

        # User 1's messages gone
        assert load_messages(conv1.id) == []
        # User 2's messages intact
        msgs2 = load_messages(conv2.id)
        assert len(msgs2) == 1
        assert msgs2[0]["content"] == "User 2 msg"


# ===========================================================================
# Cross-module integration: conversation + message ops together
# ===========================================================================


class TestConversationMessageRoundTrip:
    """End-to-end round-trip: create conversation → save messages → load."""

    def test_full_lifecycle(self):
        """R2.1, R2.2, R3.1, R3.2: Full conversation lifecycle."""
        uid = _create_user("lifecycle-1")

        # 1. Create conversation (R2.2: acp_session_id initially NULL)
        conv = create_conversation(uid, title="Portfolio review")
        assert conv.acp_session_id is None

        # 2. Bind ACP session (simulates first turn)
        set_acp_session_id(conv.id, "sess-abc-123")
        updated = get_conversation(conv.id)
        assert updated.acp_session_id == "sess-abc-123"

        # 3. Save user message (R3.1)
        save_message(conv.id, "user", "Show my portfolio")

        # 4. Save assistant message + tool call (R3.2)
        save_message(conv.id, "assistant", "Here's your portfolio analysis.")
        save_message(conv.id, "tool", "mf_analyze result", {"tool_name": "mf_analyze"})

        # 5. Verify messages load in order
        msgs = load_messages(conv.id)
        assert len(msgs) == 3
        assert msgs[0]["role"] == "user"
        assert msgs[1]["role"] == "assistant"
        assert msgs[2]["role"] == "tool"
        assert msgs[2]["metadata"] == {"tool_name": "mf_analyze"}

        # 6. Archive
        archive_conversation(conv.id)
        convs = list_conversations(uid)
        assert len(convs) == 0

        # 7. Still accessible via get_conversation
        archived = get_conversation(conv.id)
        assert archived is not None
        assert archived.archived_at is not None

    def test_multi_conversation_ownership_scoping(self):
        """R2.5, R2.6: Complete ownership isolation between users."""
        user_a = _create_user("scope-a")
        user_b = _create_user("scope-b")

        # Each user creates conversations
        conv_a1 = create_conversation(user_a, title="A's insurance")
        conv_a2 = create_conversation(user_a, title="A's tax")
        conv_b1 = create_conversation(user_b, title="B's loans")

        # Save messages in each
        save_message(conv_a1.id, "user", "Insurance question")
        save_message(conv_a2.id, "user", "Tax question")
        save_message(conv_b1.id, "user", "Loan question")

        # User A sees only their conversations
        a_convs = list_conversations(user_a)
        assert len(a_convs) == 2
        a_titles = {c.title for c in a_convs}
        assert a_titles == {"A's insurance", "A's tax"}

        # User B sees only their conversations
        b_convs = list_conversations(user_b)
        assert len(b_convs) == 1
        assert b_convs[0].title == "B's loans"

        # Messages are isolated
        assert load_messages(conv_a1.id)[0]["content"] == "Insurance question"
        assert load_messages(conv_b1.id)[0]["content"] == "Loan question"

        # last_messages_for_user scoped correctly
        a_last = last_messages_for_user(user_a, conv_a1.id, limit=10)
        assert len(a_last) == 1
        assert a_last[0]["content"] == "Insurance question"

    def test_acp_session_id_persists_across_reads(self):
        """Verify acp_session_id survives create → set → list → get cycle."""
        uid = _create_user("persist-sess-1")
        conv = create_conversation(uid, title="Persistent")

        set_acp_session_id(conv.id, "durable-session-xyz")

        # Verify via list
        convs = list_conversations(uid)
        assert convs[0].acp_session_id == "durable-session-xyz"

        # Verify via get
        fetched = get_conversation(conv.id)
        assert fetched.acp_session_id == "durable-session-xyz"
