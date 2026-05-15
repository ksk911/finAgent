"""Smoke test for message_ops module and legacy compat layer.

Uses the shared test_db fixture from conftest.py which provides a fresh
SQLite database for each test.
"""
import pytest

from finagent.storage.message_ops import (
    save_message,
    load_messages,
    last_messages_for_user,
    get_active_conversation,
    clear_messages,
)
from finagent.storage._legacy_compat import (
    save_message_legacy,
    load_conversation,
    clear_conversation,
)
from finagent.storage.conversation_ops import create_conversation
from finagent.storage.database import get_session
from finagent.storage.models import User


def _create_user(google_id="msg-test-user") -> int:
    """Create a test user and return its id."""
    with get_session() as s:
        u = User(google_id=google_id, email="test@test.com", name="Test")
        s.add(u)
        s.commit()
        s.refresh(u)
        return u.id


class TestSaveAndLoadMessages:
    def test_save_and_load_round_trip(self):
        user_id = _create_user("round-trip-1")
        conv = create_conversation(user_id, title="Test")

        msg_id = save_message(conv.id, "user", "Hello world", {"type": "test"})
        assert msg_id > 0

        msg_id2 = save_message(conv.id, "assistant", "Hi there!", {"type": "reply"})
        assert msg_id2 > msg_id

        msgs = load_messages(conv.id, limit=50)
        assert len(msgs) == 2
        assert msgs[0]["role"] == "user"
        assert msgs[0]["content"] == "Hello world"
        assert msgs[0]["metadata"] == {"type": "test"}
        assert msgs[1]["role"] == "assistant"
        assert msgs[1]["content"] == "Hi there!"

    def test_load_messages_chronological_order(self):
        user_id = _create_user("chrono-1")
        conv = create_conversation(user_id)

        save_message(conv.id, "user", "First")
        save_message(conv.id, "assistant", "Second")
        save_message(conv.id, "user", "Third")

        msgs = load_messages(conv.id)
        assert [m["content"] for m in msgs] == ["First", "Second", "Third"]

    def test_load_messages_respects_limit(self):
        user_id = _create_user("limit-1")
        conv = create_conversation(user_id)

        for i in range(10):
            save_message(conv.id, "user", f"Message {i}")

        msgs = load_messages(conv.id, limit=3)
        # Should get the first 3 (chronological, limited)
        assert len(msgs) == 3
        assert msgs[0]["content"] == "Message 0"

    def test_save_message_invalid_conversation(self):
        with pytest.raises(ValueError, match="not found"):
            save_message(9999, "user", "Orphan message")


class TestLastMessagesForUser:
    def test_returns_recent_messages_in_order(self):
        user_id = _create_user("last-msgs-1")
        conv = create_conversation(user_id)

        save_message(conv.id, "user", "Msg 1")
        save_message(conv.id, "assistant", "Msg 2")
        save_message(conv.id, "user", "Msg 3")
        save_message(conv.id, "assistant", "Msg 4")

        last = last_messages_for_user(user_id, conv.id, limit=2)
        assert len(last) == 2
        # Should be the last 2 in chronological order
        assert last[0]["content"] == "Msg 3"
        assert last[1]["content"] == "Msg 4"

    def test_limit_larger_than_available(self):
        user_id = _create_user("last-msgs-2")
        conv = create_conversation(user_id)

        save_message(conv.id, "user", "Only one")

        last = last_messages_for_user(user_id, conv.id, limit=100)
        assert len(last) == 1


class TestGetActiveConversation:
    def test_creates_default_when_none_exists(self):
        user_id = _create_user("active-conv-1")
        conv_id = get_active_conversation(user_id)
        assert conv_id > 0

    def test_returns_existing_conversation(self):
        user_id = _create_user("active-conv-2")
        conv = create_conversation(user_id, title="Existing")

        conv_id = get_active_conversation(user_id)
        assert conv_id == conv.id

    def test_idempotent(self):
        user_id = _create_user("active-conv-3")
        conv_id1 = get_active_conversation(user_id)
        conv_id2 = get_active_conversation(user_id)
        assert conv_id1 == conv_id2

    def test_returns_most_recent_active(self):
        user_id = _create_user("active-conv-4")
        conv1 = create_conversation(user_id, title="Old")
        conv2 = create_conversation(user_id, title="New")

        # Touch conv2 so it's most recent
        save_message(conv2.id, "user", "Recent activity")

        conv_id = get_active_conversation(user_id)
        assert conv_id == conv2.id


class TestLegacyCompat:
    def test_save_message_legacy(self):
        user_id = _create_user("legacy-1")
        msg_id = save_message_legacy(user_id, "user", "Legacy msg", {"type": "old"})
        assert msg_id > 0

        msgs = load_conversation(user_id, limit=50)
        assert len(msgs) == 1
        assert msgs[0]["role"] == "user"
        assert msgs[0]["content"] == "Legacy msg"
        assert msgs[0]["metadata"] == {"type": "old"}

    def test_load_conversation_legacy(self):
        user_id = _create_user("legacy-2")
        save_message_legacy(user_id, "user", "First")
        save_message_legacy(user_id, "assistant", "Second")

        msgs = load_conversation(user_id, limit=50)
        assert len(msgs) == 2
        assert msgs[0]["role"] == "user"
        assert msgs[1]["role"] == "assistant"

    def test_clear_conversation_legacy(self):
        user_id = _create_user("legacy-3")
        save_message_legacy(user_id, "user", "To be cleared")

        clear_conversation(user_id)
        msgs = load_conversation(user_id, limit=50)
        assert len(msgs) == 0

    def test_clear_messages(self):
        user_id = _create_user("legacy-4")
        conv = create_conversation(user_id)
        save_message(conv.id, "user", "Will be cleared")

        clear_messages(user_id)
        msgs = load_messages(conv.id)
        assert len(msgs) == 0


class TestConversationIsolation:
    def test_messages_isolated_between_conversations(self):
        user_id = _create_user("isolation-1")
        conv1 = create_conversation(user_id, title="Conv 1")
        conv2 = create_conversation(user_id, title="Conv 2")

        save_message(conv1.id, "user", "In conv 1")
        save_message(conv2.id, "user", "In conv 2")

        msgs1 = load_messages(conv1.id)
        msgs2 = load_messages(conv2.id)

        assert len(msgs1) == 1
        assert msgs1[0]["content"] == "In conv 1"
        assert len(msgs2) == 1
        assert msgs2[0]["content"] == "In conv 2"

    def test_messages_isolated_between_users(self):
        user1 = _create_user("isolation-user1")
        user2 = _create_user("isolation-user2")

        conv1 = create_conversation(user1)
        conv2 = create_conversation(user2)

        save_message(conv1.id, "user", "User 1 msg")
        save_message(conv2.id, "user", "User 2 msg")

        msgs1 = load_messages(conv1.id)
        msgs2 = load_messages(conv2.id)

        assert len(msgs1) == 1
        assert msgs1[0]["content"] == "User 1 msg"
        assert len(msgs2) == 1
        assert msgs2[0]["content"] == "User 2 msg"
