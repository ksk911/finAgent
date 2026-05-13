"""Initial schema — all tables for Arth v1.

Revision ID: 001
Revises: None
Create Date: 2025-05-12
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- Users ---
    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("google_id", sa.String, unique=True, nullable=False),
        sa.Column("email", sa.String),
        sa.Column("name", sa.String),
        sa.Column("picture", sa.String),
        sa.Column("access_status", sa.String, server_default="waitlist"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
    )

    # --- Invite Codes ---
    op.create_table(
        "invite_codes",
        sa.Column("code", sa.String, primary_key=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("max_uses", sa.Integer, server_default="1"),
        sa.Column("used_count", sa.Integer, server_default="0"),
        sa.Column("note", sa.String, server_default=""),
    )

    # --- Holdings (legacy) ---
    op.create_table(
        "holdings",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id")),
        sa.Column("folio", sa.String),
        sa.Column("scheme_name", sa.String),
        sa.Column("data", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "folio", "scheme_name", name="uq_holdings_user_folio_scheme"),
    )

    # --- NAV Cache ---
    op.create_table(
        "nav_cache",
        sa.Column("amfi_code", sa.String, primary_key=True),
        sa.Column("nav", sa.Float),
        sa.Column("expense_ratio", sa.Float, server_default="0"),
        sa.Column("scheme_name", sa.String),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
    )

    # --- NAV History ---
    op.create_table(
        "nav_history",
        sa.Column("amfi_code", sa.String, primary_key=True),
        sa.Column("date", sa.String, primary_key=True),
        sa.Column("nav", sa.Float),
    )

    # --- NAV History Meta ---
    op.create_table(
        "nav_history_meta",
        sa.Column("amfi_code", sa.String, primary_key=True),
        sa.Column("last_fetched", sa.String),
    )

    # --- Goals ---
    op.create_table(
        "goals",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("template", sa.String, nullable=False),
        sa.Column("target_amount", sa.Float, nullable=False),
        sa.Column("target_date", sa.String, nullable=False),
        sa.Column("linked_folios", sa.JSON, server_default="[]"),
        sa.Column("growth_rate", sa.Float, server_default="0.10"),
        sa.Column("status", sa.String, server_default="active"),
        sa.Column("description", sa.Text, server_default=""),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
    )

    # --- User Profiles ---
    op.create_table(
        "user_profiles",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("data", sa.JSON, nullable=False),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
    )

    # --- Conversations ---
    op.create_table(
        "conversations",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("role", sa.String, nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("metadata", sa.JSON, server_default="{}"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.create_index("idx_conv_user", "conversations", ["user_id", "created_at"])

    # --- User Snapshots ---
    op.create_table(
        "user_snapshots",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("snapshot", sa.Text, nullable=False),
        sa.Column("trigger", sa.String, nullable=False, server_default="onboarding"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.create_index("idx_snap_user", "user_snapshots", ["user_id", "created_at"])

    # --- User Assets (unified asset layer) ---
    op.create_table(
        "user_assets",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("asset_type", sa.String, nullable=False),
        sa.Column("data", sa.JSON, nullable=False),
        sa.Column("source", sa.String, server_default="declared"),
        sa.Column("source_detail", sa.String, server_default="chat"),
        sa.Column("verified_at", sa.DateTime),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.create_index("idx_assets_user", "user_assets", ["user_id", "asset_type"])


def downgrade() -> None:
    op.drop_table("user_assets")
    op.drop_table("user_snapshots")
    op.drop_table("conversations")
    op.drop_table("user_profiles")
    op.drop_table("goals")
    op.drop_table("nav_history_meta")
    op.drop_table("nav_history")
    op.drop_table("nav_cache")
    op.drop_table("holdings")
    op.drop_table("invite_codes")
    op.drop_table("users")
