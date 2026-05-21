"""Property-based test for Alembic migration ``002_conversations``.

**Property 4: Migration preserves message count and order per user**

Validates: Requirement 14.4, 3.5, 3.6 (see ``.kiro/specs/agent-acp``)

For arbitrary databases at revision ``001`` containing 1..10 users with
0..20 legacy messages each, after applying migration ``002``:

1. Exactly one ``Default`` conversation exists for every user that had
   >= 1 legacy message; users with zero messages get no default
   conversation.
2. The per-user message count is preserved (no rows lost, no rows
   duplicated).
3. ``created_at`` ordering is preserved when listing messages by the
   newly-assigned ``conversation_id``.
4. Bonus check supporting Requirement 3.6: every ``messages`` row has a
   non-NULL ``conversation_id`` after upgrade.

The test bypasses the autouse ``test_db`` fixture in ``tests/conftest.py``
(which calls ``init_db()`` and short-circuits Alembic) by allocating a
fresh DB file per Hypothesis example, pointing ``DATABASE_URL`` at it,
and driving Alembic programmatically.
"""
from __future__ import annotations

import datetime as dt
import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine, text


# Resolve absolute paths so the test does not depend on the pytest cwd.
SRC_DIR = Path(__file__).resolve().parent.parent.parent  # tests/storage/X.py -> src/
ALEMBIC_DIR = SRC_DIR / "alembic"


def _alembic_cfg(db_url: str) -> Config:
    """Build an Alembic ``Config`` that targets ``db_url`` and the local
    migrations folder, without depending on ``alembic.ini`` or cwd.

    ``alembic/env.py`` reads ``DATABASE_URL`` from the environment, so the
    caller MUST set that env var before invoking ``command.upgrade``. The
    ``sqlalchemy.url`` option is also set for completeness but is not the
    primary mechanism by which the URL flows into ``env.py``.
    """
    cfg = Config()
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@st.composite
def _user_message_corpora(draw) -> list[list[tuple[str, str]]]:
    """Generate a corpus of legacy messages keyed by user index.

    Returns a list of ``N`` (1 <= N <= 10) per-user message lists. Each
    per-user list has 0..20 ``(role, content)`` pairs. Roles are drawn
    from ``{"user", "assistant"}`` and content is short text.
    """
    n_users = draw(st.integers(min_value=1, max_value=10))
    corpora: list[list[tuple[str, str]]] = []
    for _ in range(n_users):
        m = draw(st.integers(min_value=0, max_value=20))
        msgs = draw(
            st.lists(
                st.tuples(
                    st.sampled_from(["user", "assistant"]),
                    st.text(min_size=0, max_size=50),
                ),
                min_size=m,
                max_size=m,
            )
        )
        corpora.append(msgs)
    return corpora


@settings(
    max_examples=20,
    deadline=None,
    # ``tmp_path`` is function-scoped; Hypothesis warns when reusing a
    # function-scoped fixture across examples, but that is exactly what
    # we want here — each example creates its own sub-path under it.
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(corpora=_user_message_corpora())
def test_migration_002_preserves_count_and_order(
    corpora: list[list[tuple[str, str]]],
    tmp_path: Path,
) -> None:
    """Property 4: migration preserves message count and order per user."""
    # Each Hypothesis example gets a brand-new SQLite file to avoid
    # locking and stale-state issues across iterations.
    db_file = tmp_path / f"db_{uuid.uuid4().hex}.db"
    db_url = f"sqlite:///{db_file}"

    # Save & override DATABASE_URL so ``alembic/env.py::_get_url`` resolves
    # to our fresh file. Restore in ``finally``.
    saved_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = db_url

    # The autouse ``test_db`` fixture has already created an engine
    # against ITS DB path. Reset the cache so any production code that
    # might lazily read it during this test (none should) sees fresh
    # state. We also reset on teardown so following tests are unaffected.
    from finagent.storage.database import reset_engine

    reset_engine()

    try:
        cfg = _alembic_cfg(db_url)

        # Bring DB to revision 001 only — the legacy schema where the
        # physical ``conversations`` table is actually a per-user message
        # log (id, user_id, role, content, metadata, created_at).
        command.upgrade(cfg, "001")

        # Use a dedicated engine for inserts/reads. ``check_same_thread``
        # mirrors the production setup for SQLite.
        engine = create_engine(db_url, connect_args={"check_same_thread": False})

        # Generate strictly-orderable timestamps per user: index-based
        # offsets from a fixed base avoid Hypothesis-generated date
        # ambiguity and guarantee a well-defined ORDER BY.
        base = dt.datetime(2026, 1, 1, 0, 0, 0)

        # Track expected post-migration state per inserted user_id.
        expected: dict[int, list[tuple[str, str]]] = {}
        user_ids: list[int] = []

        with engine.begin() as conn:
            for idx, msgs in enumerate(corpora):
                gid = f"prop-test-google-{idx}-{uuid.uuid4().hex}"
                result = conn.execute(
                    text(
                        "INSERT INTO users "
                        "  (google_id, email, name, picture, access_status) "
                        "VALUES (:gid, :email, :name, '', 'active')"
                    ),
                    {
                        "gid": gid,
                        "email": f"{gid}@test",
                        "name": f"User {idx}",
                    },
                )
                uid = int(result.lastrowid)
                user_ids.append(uid)

                expected[uid] = []
                for i, (role, content) in enumerate(msgs):
                    created_at = base + dt.timedelta(seconds=i)
                    conn.execute(
                        text(
                            "INSERT INTO conversations "
                            "  (user_id, role, content, metadata, created_at) "
                            "VALUES (:uid, :role, :content, '{}', :ca)"
                        ),
                        {
                            "uid": uid,
                            "role": role,
                            "content": content,
                            "ca": created_at.strftime("%Y-%m-%d %H:%M:%S"),
                        },
                    )
                    expected[uid].append((role, content))

        # Apply migration 002 — the migration under test.
        command.upgrade(cfg, "002")

        users_with_msgs = [uid for uid, msgs in expected.items() if msgs]

        with engine.connect() as conn:
            # 1. Exactly N default conversations exist, one per user with
            #    >= 1 legacy message. Users with zero messages get none.
            n_default = conn.execute(
                text(
                    "SELECT COUNT(*) FROM conversations WHERE title = 'Default'"
                )
            ).scalar()
            assert n_default == len(users_with_msgs), (
                f"expected {len(users_with_msgs)} Default conversations, "
                f"got {n_default}"
            )

            for uid in user_ids:
                expected_msgs = expected[uid]

                # 2. Per-user message count is preserved.
                count = conn.execute(
                    text(
                        "SELECT COUNT(*) FROM messages WHERE user_id = :u"
                    ),
                    {"u": uid},
                ).scalar()
                assert count == len(expected_msgs), (
                    f"user {uid}: expected {len(expected_msgs)} messages, "
                    f"got {count}"
                )

                if not expected_msgs:
                    # Users with zero messages must NOT receive a default
                    # conversation (Requirement 3.5).
                    n = conn.execute(
                        text(
                            "SELECT COUNT(*) FROM conversations "
                            "WHERE user_id = :u AND title = 'Default'"
                        ),
                        {"u": uid},
                    ).scalar()
                    assert n == 0, (
                        f"user {uid} had no messages but received "
                        f"{n} default conversation(s)"
                    )
                    continue

                # Resolve the user's single Default conversation id.
                conv_rows = conn.execute(
                    text(
                        "SELECT id FROM conversations "
                        "WHERE user_id = :u AND title = 'Default'"
                    ),
                    {"u": uid},
                ).fetchall()
                assert len(conv_rows) == 1, (
                    f"user {uid}: expected exactly one Default conversation, "
                    f"got {len(conv_rows)}"
                )
                cid = conv_rows[0][0]

                # 3. Order is preserved when listing by conversation_id.
                rows = conn.execute(
                    text(
                        "SELECT role, content FROM messages "
                        "WHERE conversation_id = :c ORDER BY created_at"
                    ),
                    {"c": cid},
                ).fetchall()
                assert [(r, c) for r, c in rows] == expected_msgs, (
                    f"user {uid}: order or content mismatch after migration"
                )

            # 4. Bonus (Requirement 3.6): no orphan rows after upgrade.
            n_null = conn.execute(
                text(
                    "SELECT COUNT(*) FROM messages WHERE conversation_id IS NULL"
                )
            ).scalar()
            assert n_null == 0, (
                f"{n_null} messages rows have NULL conversation_id after "
                "migration; expected zero"
            )

        engine.dispose()
    finally:
        # Restore the env var to whatever conftest set up.
        if saved_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = saved_url
        reset_engine()
