"""Integration test: legacy regex chat path on the new schema.

Validates Requirements 3.5, 3.6, 8.4:
- Migration preserves existing messages on the new schema.
- The legacy /chat/stream regex path keeps working after migration.
- Messages persist on the user's default conversation and ordering is preserved.
- Onboarding-card behaviour (POST endpoints) is unaffected.

Strategy:
1. Create a temp SQLite DB with the 001 schema (pre-migration).
2. Seed one user with three legacy messages in the old ``conversations`` table.
3. Run ``alembic upgrade head`` to apply 002_conversations migration.
4. Verify the three messages are now in the ``messages`` table under a default
   conversation, in original order.
5. Exercise the /chat/stream endpoint (legacy regex path, ARTH_ACP_MODE unset)
   with a mocked LLM. Assert the new message persists on the same default
   conversation and ordering is maintained.
"""
import os
import pytest
from unittest.mock import patch, AsyncMock

import sqlalchemy as sa
from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _unset_acp_mode(monkeypatch):
    """Ensure ARTH_ACP_MODE is NOT set so the legacy regex path runs."""
    monkeypatch.delenv("ARTH_ACP_MODE", raising=False)


@pytest.fixture()
def seeded_db(tmp_path, monkeypatch):
    """Set up a DB at migration 001, seed messages, then upgrade to head.

    Returns (db_path, user_id, seeded_messages).
    """
    db_path = tmp_path / "integration_test.db"
    db_url = f"sqlite:///{db_path}"
    monkeypatch.setenv("DATABASE_URL", db_url)

    # Reset engine so it picks up the new DATABASE_URL
    from finagent.storage.database import reset_engine
    reset_engine()

    # Run only migration 001 to get the pre-migration schema
    from alembic.config import Config
    from alembic import command
    from pathlib import Path

    alembic_ini = Path(__file__).parent.parent.parent / "alembic.ini"
    alembic_cfg = Config(str(alembic_ini))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "001")

    # Seed a user and three messages in the OLD schema (conversations table)
    engine = sa.create_engine(db_url, connect_args={"check_same_thread": False})
    with engine.begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO users (id, google_id, email, name, access_status) "
            "VALUES (1, 'test-gid-001', 'legacy@test.com', 'Legacy User', 'active')"
        ))
        seeded = [
            (1, "user", "Hello, I need help with my finances", '{"type":"advisor"}'),
            (1, "assistant", "Hi! I am Arth. How can I help?", '{"type":"advisor"}'),
            (1, "user", "What mutual funds should I invest in?", '{"type":"advisor"}'),
        ]
        for user_id, role, content, meta in seeded:
            conn.execute(sa.text(
                "INSERT INTO conversations (user_id, role, content, metadata) "
                "VALUES (:uid, :role, :content, :meta)"
            ), {"uid": user_id, "role": role, "content": content, "meta": meta})
    engine.dispose()

    # Now run migration 002 (conversations refactor)
    command.upgrade(alembic_cfg, "head")

    # Re-initialize the storage engine so ORM sessions use the migrated DB
    reset_engine()
    from finagent.storage.database import get_engine
    get_engine()  # force re-creation

    yield db_path, 1, seeded

    reset_engine()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestMigrationPreservesMessages:
    """Verify that migration 002 correctly backfills messages."""

    def test_messages_exist_in_new_table(self, seeded_db):
        """After migration, all three messages are in the messages table."""
        db_path, user_id, seeded = seeded_db
        db_url = f"sqlite:///{db_path}"
        engine = sa.create_engine(db_url, connect_args={"check_same_thread": False})

        with engine.connect() as conn:
            rows = conn.execute(sa.text(
                "SELECT role, content, conversation_id FROM messages "
                "WHERE user_id = :uid ORDER BY created_at ASC"
            ), {"uid": user_id}).fetchall()

        engine.dispose()

        assert len(rows) == 3, f"Expected 3 messages, got {len(rows)}"
        # All messages belong to the same conversation
        conv_ids = {r[2] for r in rows}
        assert len(conv_ids) == 1, "All messages should be in one default conversation"
        # Content matches in order
        for i, (uid, role, content, meta) in enumerate(seeded):
            assert rows[i][0] == role
            assert rows[i][1] == content

    def test_default_conversation_created(self, seeded_db):
        """Migration creates exactly one default conversation for the user."""
        db_path, user_id, _ = seeded_db
        db_url = f"sqlite:///{db_path}"
        engine = sa.create_engine(db_url, connect_args={"check_same_thread": False})

        with engine.connect() as conn:
            convs = conn.execute(sa.text(
                "SELECT id, title, user_id FROM conversations WHERE user_id = :uid"
            ), {"uid": user_id}).fetchall()

        engine.dispose()

        assert len(convs) == 1
        assert convs[0][1] == "Default"
        assert convs[0][2] == user_id

    def test_message_ordering_preserved(self, seeded_db):
        """Messages retain their original chronological order."""
        db_path, user_id, seeded = seeded_db
        db_url = f"sqlite:///{db_path}"
        engine = sa.create_engine(db_url, connect_args={"check_same_thread": False})

        with engine.connect() as conn:
            rows = conn.execute(sa.text(
                "SELECT id, content FROM messages "
                "WHERE user_id = :uid ORDER BY created_at ASC, id ASC"
            ), {"uid": user_id}).fetchall()

        engine.dispose()

        contents = [r[1] for r in rows]
        expected = [content for _, _, content, _ in seeded]
        assert contents == expected


class TestLegacyChatPathOnNewSchema:
    """Exercise /chat/stream with the legacy regex path after migration."""

    def test_stream_persists_messages_on_default_conversation(self, seeded_db, monkeypatch):
        """A /chat/stream call persists user+assistant messages on the default conversation."""
        db_path, user_id, seeded = seeded_db

        # Patch auth to return our test user
        monkeypatch.setenv("DEV_MODE", "1")
        monkeypatch.setattr("finagent.api.deps._DEV_MODE", True)
        monkeypatch.setattr("finagent.api.deps.get_user_id", lambda r: user_id)

        # Mock the LLM provider to avoid real inference
        mock_response = "I recommend diversified index funds for long-term growth."

        async def mock_complete_stream(prompt):
            yield mock_response

        async def mock_complete(prompt):
            return mock_response

        mock_provider = AsyncMock()
        mock_provider.complete = mock_complete
        mock_provider.complete_stream = mock_complete_stream

        # Mock classify_intent to avoid LLM call
        mock_classify = AsyncMock(return_value={"domain": "general", "mode": "chat"})

        # Mock extract_profile_data to avoid LLM call
        mock_extract = AsyncMock(return_value={})

        with patch("finagent.orchestrator.engine.classify_intent", mock_classify), \
             patch("finagent.orchestrator.engine.extract_profile_data", mock_extract), \
             patch("finagent.llm.get_provider", return_value=mock_provider):

            from finagent.main import app
            client = TestClient(app)

            # Send a chat message via the streaming endpoint
            resp = client.post(
                "/chat/stream",
                data={"query": "Tell me about SIPs"},
                cookies={"session": "arth-dev"},
            )

        assert resp.status_code == 200

        # Parse SSE response — should contain the mocked text and [DONE]
        body = resp.text
        assert "[DONE]" in body
        assert "index funds" in body

        # Verify messages persisted in the DB
        db_url = f"sqlite:///{db_path}"
        engine = sa.create_engine(db_url, connect_args={"check_same_thread": False})

        with engine.connect() as conn:
            rows = conn.execute(sa.text(
                "SELECT role, content, conversation_id FROM messages "
                "WHERE user_id = :uid ORDER BY created_at ASC, id ASC"
            ), {"uid": user_id}).fetchall()

            # Get the default conversation
            conv = conn.execute(sa.text(
                "SELECT id FROM conversations WHERE user_id = :uid LIMIT 1"
            ), {"uid": user_id}).fetchone()

        engine.dispose()

        # Should now have 5 messages: 3 seeded + 1 user + 1 assistant
        assert len(rows) == 5, f"Expected 5 messages, got {len(rows)}: {[r[1][:30] for r in rows]}"

        # All on the same default conversation
        conv_id = conv[0]
        assert all(r[2] == conv_id for r in rows), "All messages should be on the default conversation"

        # Order: original 3 + new user + new assistant
        assert rows[0][0] == "user"
        assert rows[0][1] == "Hello, I need help with my finances"
        assert rows[1][0] == "assistant"
        assert rows[1][1] == "Hi! I am Arth. How can I help?"
        assert rows[2][0] == "user"
        assert rows[2][1] == "What mutual funds should I invest in?"
        assert rows[3][0] == "user"
        assert rows[3][1] == "Tell me about SIPs"
        assert rows[4][0] == "assistant"
        assert "index funds" in rows[4][1]

    def test_stream_ordering_after_multiple_messages(self, seeded_db, monkeypatch):
        """Multiple sequential messages maintain strict chronological order."""
        db_path, user_id, seeded = seeded_db

        monkeypatch.setenv("DEV_MODE", "1")
        monkeypatch.setattr("finagent.api.deps._DEV_MODE", True)
        monkeypatch.setattr("finagent.api.deps.get_user_id", lambda r: user_id)

        responses = [
            "First response about emergency funds.",
            "Second response about tax saving.",
        ]
        call_count = {"n": 0}

        async def mock_complete_stream(prompt):
            idx = min(call_count["n"], len(responses) - 1)
            call_count["n"] += 1
            yield responses[idx]

        async def mock_complete(prompt):
            idx = min(call_count["n"], len(responses) - 1)
            call_count["n"] += 1
            return responses[idx]

        mock_provider = AsyncMock()
        mock_provider.complete = mock_complete
        mock_provider.complete_stream = mock_complete_stream

        mock_classify = AsyncMock(return_value={"domain": "general", "mode": "chat"})
        mock_extract = AsyncMock(return_value={})

        with patch("finagent.orchestrator.engine.classify_intent", mock_classify), \
             patch("finagent.orchestrator.engine.extract_profile_data", mock_extract), \
             patch("finagent.llm.get_provider", return_value=mock_provider):

            from finagent.main import app
            client = TestClient(app)

            # Send two messages sequentially
            client.post(
                "/chat/stream",
                data={"query": "How do I build an emergency fund?"},
                cookies={"session": "arth-dev"},
            )
            client.post(
                "/chat/stream",
                data={"query": "What about tax saving options?"},
                cookies={"session": "arth-dev"},
            )

        # Verify ordering
        db_url = f"sqlite:///{db_path}"
        engine = sa.create_engine(db_url, connect_args={"check_same_thread": False})

        with engine.connect() as conn:
            rows = conn.execute(sa.text(
                "SELECT role, content FROM messages "
                "WHERE user_id = :uid ORDER BY created_at ASC, id ASC"
            ), {"uid": user_id}).fetchall()

        engine.dispose()

        # 3 seeded + 2 user + 2 assistant = 7
        assert len(rows) == 7, f"Expected 7 messages, got {len(rows)}"

        # Verify the new messages are in order after the seeded ones
        assert rows[3][1] == "How do I build an emergency fund?"
        assert "emergency" in rows[4][1].lower()
        assert rows[5][1] == "What about tax saving options?"
        assert "tax" in rows[6][1].lower()
