"""Add shelved_at to tax_documents for soft-archive on clear-filing.

Revision ID: 006
Revises: 005
Create Date: 2026-06-25
"""
from alembic import op
import sqlalchemy as sa

revision = "006"
down_revision = "005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tax_documents", sa.Column("shelved_at", sa.DateTime, nullable=True))
    op.create_index("idx_tax_doc_active", "tax_documents", ["user_id", "assessment_year", "shelved_at"])


def downgrade() -> None:
    op.drop_index("idx_tax_doc_active", table_name="tax_documents")
    op.drop_column("tax_documents", "shelved_at")
