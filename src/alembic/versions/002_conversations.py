"""Conversations + messages refactor.

Renames the legacy ``conversations`` (which was actually a per-user
message log) to ``messages``, creates a new ``conversations`` table, and
backfills one default conversation per existing user.

Rename rather than copy: preserves message ids and autoincrement state.
Downgrade is lossy — message rows survive but the conversation grouping
introduced by the upgrade is dropped.

Revision ID: 002
Revises: 001
Create Date: 2026-05-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()

    # Rename legacy ``conversations`` (a messages table) to ``messages``.
    op.drop_index("idx_conv_user", table_name="conversations")
    op.rename_table("conversations", "messages")

    op.create_table(
        "conversations",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column("acp_session_id", sa.String, nullable=True),
        sa.Column("title", sa.String, nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("last_message_at", sa.DateTime, nullable=True),
        sa.Column("archived_at", sa.DateTime, nullable=True),
    )
    op.create_index(
        "idx_conversations_user",
        "conversations",
        ["user_id", "archived_at", sa.text("last_message_at DESC")],
    )

    # Add nullable FK; backfill below; tighten to NOT NULL afterwards.
    # Named constraint so SQLite batch mode (env.py: render_as_batch=True)
    # can recreate the table.
    with op.batch_alter_table("messages") as batch_op:
        batch_op.add_column(
            sa.Column(
                "conversation_id",
                sa.Integer,
                sa.ForeignKey(
                    "conversations.id",
                    name="fk_messages_conversation_id_conversations",
                ),
                nullable=True,
            )
        )

    # Backfill: one Default conversation per user that has messages.
    distinct_users = bind.execute(
        sa.text(
            "SELECT DISTINCT user_id FROM messages "
            "WHERE user_id IS NOT NULL ORDER BY user_id"
        )
    ).fetchall()

    for (user_id,) in distinct_users:
        last_at = bind.execute(
            sa.text("SELECT MAX(created_at) FROM messages WHERE user_id = :uid"),
            {"uid": user_id},
        ).scalar()

        bind.execute(
            sa.text(
                "INSERT INTO conversations "
                "  (user_id, acp_session_id, title, created_at, last_message_at, archived_at) "
                "VALUES "
                "  (:uid, NULL, 'Default', CURRENT_TIMESTAMP, :last_at, NULL)"
            ),
            {"uid": user_id, "last_at": last_at},
        )

        # Portable across SQLite/Postgres — RETURNING isn't available on
        # raw text() and lastrowid is dialect-specific.
        new_conv_id = bind.execute(
            sa.text(
                "SELECT id FROM conversations "
                "WHERE user_id = :uid AND title = 'Default' "
                "ORDER BY id DESC LIMIT 1"
            ),
            {"uid": user_id},
        ).scalar()

        bind.execute(
            sa.text(
                "UPDATE messages SET conversation_id = :cid "
                "WHERE user_id = :uid AND conversation_id IS NULL"
            ),
            {"cid": new_conv_id, "uid": user_id},
        )

    # Drop orphan rows (user_id IS NULL — allowed by 001's schema but
    # incompatible with the NOT NULL invariant we're about to establish).
    bind.execute(sa.text("DELETE FROM messages WHERE conversation_id IS NULL"))

    with op.batch_alter_table("messages") as batch_op:
        batch_op.alter_column(
            "conversation_id",
            existing_type=sa.Integer(),
            nullable=False,
        )

    op.create_index(
        "idx_messages_conversation",
        "messages",
        ["conversation_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("idx_messages_conversation", table_name="messages")

    with op.batch_alter_table("messages") as batch_op:
        batch_op.drop_column("conversation_id")

    op.drop_index("idx_conversations_user", table_name="conversations")
    op.drop_table("conversations")

    op.rename_table("messages", "conversations")
    op.create_index("idx_conv_user", "conversations", ["user_id", "created_at"])
