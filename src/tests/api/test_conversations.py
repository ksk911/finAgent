"""Unit tests for /conversations routes and ACP chat path in chat.py.

Uses an in-memory SQLite database and FastAPI TestClient.
Validates: Requirement 2.1, 2.2, 2.6, 2.7, 3.1, 3.2, 6.1
"""
from __future__ import annotations

import os
import pytest
from unittest.mock import AsyncMock, patch, MagicMock

from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _setup_env(monkeypatch):
    """Ensure DEV_MODE is on and ACP_MODE is off for most tests."""
    monkeypatch.setenv("DEV_MODE", "1")
    monkeypatch.delenv("ARTH_ACP_MODE", raising=False)
    # Patch the module-level cached _DEV_MODE in deps (evaluated at import time)
    monkeypatch.setattr("finagent.api.deps._DEV_MODE", True)


@pytest.fixture()
def _acp_mode(monkeypatch):
    """Enable ACP mode for tests that need it."""
    monkeypatch.setenv("ARTH_ACP_MODE", "1")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """Create a TestClient with a fresh in-memory DB."""
    db_path = str(tmp_path / "test.db")
    monkeypatch.setenv("ARTH_DB_PATH", db_path)

    # Reset the storage engine so it picks up the new DB path
    from finagent.storage.database import reset_engine, init_db
    reset_engine()
    init_db()

    # Reset the cached dev user ID so it's re-created in the new DB
    import finagent.api.deps as deps_mod
    deps_mod._DEV_USER_ID = None

    # Run migrations
    from finagent.storage.database import get_engine
    from sqlalchemy import text
    engine = get_engine()

    # Import app after DB is set up
    from finagent.main import app
    with TestClient(app, cookies={}) as c:
        yield c

    reset_engine()


@pytest.fixture()
def dev_cookies():
    """Dev mode auth cookie."""
    return {"session": "arth-dev"}


@pytest.fixture()
def seed_user(client, dev_cookies):
    """Ensure the dev user exists by hitting an auth endpoint."""
    # The dev user is created lazily on first auth check
    resp = client.get("/chat/history", cookies=dev_cookies)
    assert resp.status_code == 200
    # Return the user_id
    from finagent.api.deps import _get_dev_user_id
    return _get_dev_user_id()


# ---------------------------------------------------------------------------
# Tests: GET /conversations
# ---------------------------------------------------------------------------

class TestListConversations:
    def test_empty_list(self, client, dev_cookies, seed_user):
        resp = client.get("/conversations", cookies=dev_cookies)
        assert resp.status_code == 200
        data = resp.json()
        assert "conversations" in data
        # May have a default conversation from the migration or be empty
        assert isinstance(data["conversations"], list)

    def test_list_excludes_archived_by_default(self, client, dev_cookies, seed_user):
        # Create two conversations
        client.post("/conversations", json={"title": "Active"}, cookies=dev_cookies)
        resp2 = client.post("/conversations", json={"title": "To Archive"}, cookies=dev_cookies)
        archive_id = resp2.json()["id"]

        # Archive one
        client.post(f"/conversations/{archive_id}/archive", cookies=dev_cookies)

        # List should exclude archived
        resp = client.get("/conversations", cookies=dev_cookies)
        titles = [c["title"] for c in resp.json()["conversations"]]
        assert "Active" in titles
        assert "To Archive" not in titles

    def test_list_includes_archived_when_requested(self, client, dev_cookies, seed_user):
        resp_create = client.post("/conversations", json={"title": "Archived One"}, cookies=dev_cookies)
        archive_id = resp_create.json()["id"]
        client.post(f"/conversations/{archive_id}/archive", cookies=dev_cookies)

        resp = client.get("/conversations?include_archived=true", cookies=dev_cookies)
        titles = [c["title"] for c in resp.json()["conversations"]]
        assert "Archived One" in titles

    def test_requires_auth(self, client, monkeypatch):
        # Disable DEV_MODE so the dev cookie doesn't work
        monkeypatch.setattr("finagent.api.deps._DEV_MODE", False)
        resp = client.get("/conversations")
        assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# Tests: POST /conversations
# ---------------------------------------------------------------------------

class TestCreateConversation:
    def test_create_with_title(self, client, dev_cookies, seed_user):
        resp = client.post("/conversations", json={"title": "Insurance Research"}, cookies=dev_cookies)
        assert resp.status_code == 201
        data = resp.json()
        assert data["title"] == "Insurance Research"
        assert data["id"] is not None
        assert data["acp_session_id"] is None
        assert data["archived_at"] is None

    def test_create_without_title(self, client, dev_cookies, seed_user):
        resp = client.post("/conversations", json={}, cookies=dev_cookies)
        assert resp.status_code == 201
        data = resp.json()
        assert data["title"] is None
        assert data["id"] is not None

    def test_create_without_body(self, client, dev_cookies, seed_user):
        resp = client.post("/conversations", cookies=dev_cookies)
        assert resp.status_code == 201
        data = resp.json()
        assert data["id"] is not None

    def test_requires_auth(self, client, monkeypatch):
        monkeypatch.setattr("finagent.api.deps._DEV_MODE", False)
        resp = client.post("/conversations", json={"title": "test"})
        assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# Tests: POST /conversations/{id}/archive
# ---------------------------------------------------------------------------

class TestArchiveConversation:
    def test_archive_own_conversation(self, client, dev_cookies, seed_user):
        resp = client.post("/conversations", json={"title": "To Archive"}, cookies=dev_cookies)
        conv_id = resp.json()["id"]

        resp = client.post(f"/conversations/{conv_id}/archive", cookies=dev_cookies)
        assert resp.status_code == 200
        assert resp.json()["status"] == "archived"

    def test_archive_nonexistent_returns_404(self, client, dev_cookies, seed_user):
        resp = client.post("/conversations/99999/archive", cookies=dev_cookies)
        assert resp.status_code == 404

    def test_archive_other_users_conversation_returns_403(self, client, dev_cookies, seed_user):
        """Create a conversation owned by a different user and try to archive it."""
        from finagent.storage.conversation_ops import create_conversation
        from finagent.storage.user_ops import get_or_create_user

        other_user_id = get_or_create_user("other-google-id", "other@test.com", "Other", "")
        other_conv = create_conversation(other_user_id, title="Other's conv")

        resp = client.post(f"/conversations/{other_conv.id}/archive", cookies=dev_cookies)
        assert resp.status_code == 403

    def test_requires_auth(self, client, monkeypatch):
        monkeypatch.setattr("finagent.api.deps._DEV_MODE", False)
        resp = client.post("/conversations/1/archive")
        assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# Tests: Ownership scoping
# ---------------------------------------------------------------------------

class TestOwnershipScoping:
    def test_user_only_sees_own_conversations(self, client, dev_cookies, seed_user):
        """Conversations created by another user should not appear in the list."""
        from finagent.storage.conversation_ops import create_conversation
        from finagent.storage.user_ops import get_or_create_user

        other_user_id = get_or_create_user("other-google-id-2", "other2@test.com", "Other2", "")
        create_conversation(other_user_id, title="Other's private conv")

        # Dev user's list should not include the other user's conversation
        client.post("/conversations", json={"title": "My conv"}, cookies=dev_cookies)
        resp = client.get("/conversations", cookies=dev_cookies)
        titles = [c["title"] for c in resp.json()["conversations"]]
        assert "My conv" in titles
        assert "Other's private conv" not in titles


# ---------------------------------------------------------------------------
# Tests: ACP chat path (behind ARTH_ACP_MODE=1)
# ---------------------------------------------------------------------------

class TestACPChatStream:
    """Test the ACP-driven /chat/stream path.

    These tests mock the ACPManager and ConversationRouter to avoid needing
    a real kiro-cli subprocess.
    """

    def test_legacy_path_when_acp_mode_off(self, client, dev_cookies, seed_user):
        """Without ARTH_ACP_MODE=1, the legacy regex path runs."""
        # The legacy path calls handle_query_stream which may fail without
        # a real LLM, but it should at least attempt to run (not the ACP path)
        with patch("finagent.api.chat._ACP_MODE", False):
            with patch("finagent.orchestrator.engine.handle_query_stream") as mock_stream:
                async def fake_stream(*args, **kwargs):
                    yield "Hello"

                mock_stream.return_value = fake_stream()
                resp = client.post(
                    "/chat/stream",
                    data={"query": "hello"},
                    cookies=dev_cookies,
                )
                assert resp.status_code == 200
                assert "Hello" in resp.text

    def test_acp_path_streams_events(self, client, dev_cookies, seed_user, monkeypatch):
        """With ARTH_ACP_MODE=1, the ACP path runs and streams SSE events."""
        monkeypatch.setattr("finagent.api.chat._ACP_MODE", True)

        # Mock the ACP turn to yield some events
        async def mock_acp_turn(user_id, query):
            yield "[ACTION_STATUS] Analyzing..."
            yield "Here is my response about your query."
            yield "[DONE]"

        with patch("finagent.api.chat._acp_turn", side_effect=mock_acp_turn):
            resp = client.post(
                "/chat/stream",
                data={"query": "tell me about insurance"},
                cookies=dev_cookies,
            )
            assert resp.status_code == 200
            text = resp.text
            assert "data: [ACTION_STATUS] Analyzing..." in text
            assert "data: Here is my response about your query." in text
            assert "data: [DONE]" in text

    def test_acp_chat_non_stream(self, client, dev_cookies, seed_user, monkeypatch):
        """POST /chat with ACP mode collects text and returns JSON."""
        monkeypatch.setattr("finagent.api.chat._ACP_MODE", True)

        async def mock_acp_turn(user_id, query):
            yield "Hello "
            yield "world!"
            yield "[DONE]"

        with patch("finagent.api.chat._acp_turn", side_effect=mock_acp_turn):
            resp = client.post(
                "/chat",
                data={"query": "hi"},
                cookies=dev_cookies,
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["status"] == "ok"
            assert "Hello world!" in data["response"]


# ---------------------------------------------------------------------------
# Tests: Message persistence in ACP path
# ---------------------------------------------------------------------------

class TestACPMessagePersistence:
    """Verify that the ACP path persists user and assistant messages."""

    def test_user_message_persisted_via_real_acp_turn(self, client, dev_cookies, seed_user, monkeypatch):
        """User message is saved to the messages table by the real _acp_turn logic."""
        from finagent.storage.message_ops import load_messages, get_active_conversation
        from finagent.agent.acp_manager import ACPEvent
        from finagent.agent.conversation import SessionResult
        import finagent.api.chat as chat_mod

        # Enable ACP mode
        monkeypatch.setattr(chat_mod, "_ACP_MODE", True)

        # Track whether save_message was called
        saved_messages = []
        original_save = __import__("finagent.storage.message_ops", fromlist=["save_message"]).save_message

        def tracking_save(conversation_id, role, content, meta=None):
            saved_messages.append({"conversation_id": conversation_id, "role": role, "content": content})
            return original_save(conversation_id, role, content, meta)

        monkeypatch.setattr("finagent.storage.message_ops.save_message", tracking_save)

        # Mock ACPManager
        mock_mgr = MagicMock()
        mock_mgr.ensure_started = AsyncMock()

        async def mock_prompt(session_id, wrapped_text):
            yield ACPEvent(kind="agent_message_chunk", data={"content": {"type": "text", "text": "Got it!"}}, session_id="test-session")
            yield ACPEvent(kind="end_turn", data={"stopReason": "end_turn"}, session_id="test-session")

        mock_mgr.prompt = mock_prompt

        # Mock ConversationRouter
        mock_router = MagicMock()
        mock_router.get_or_create_session = AsyncMock(
            return_value=SessionResult(session_id="test-session")
        )

        # Patch the getter functions so _acp_turn uses our mocks
        monkeypatch.setattr(chat_mod, "_get_acp_manager", lambda: mock_mgr)
        monkeypatch.setattr(chat_mod, "_get_conversation_router", lambda: mock_router)

        resp = client.post(
            "/chat/stream",
            data={"query": "test persistence message"},
            cookies=dev_cookies,
        )
        assert resp.status_code == 200
        body = resp.text
        assert "Got it!" in body
        assert "[DONE]" in body

        # Verify save_message was called with the right data
        assert len(saved_messages) >= 1, f"save_message was never called. Body: {body}"
        user_saves = [m for m in saved_messages if m["role"] == "user"]
        assert any("test persistence message" in m["content"] for m in user_saves), (
            f"User message not saved. Saved: {saved_messages}"
        )
        assistant_saves = [m for m in saved_messages if m["role"] == "assistant"]
        assert any("Got it!" in m["content"] for m in assistant_saves), (
            f"Assistant message not saved. Saved: {saved_messages}"
        )
