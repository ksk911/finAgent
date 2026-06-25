"""Add deleted_at to tax_filings for soft delete.

Revision ID: 005
Revises: 004
Create Date: 2026-06-25
"""
from alembic import op
import sqlalchemy as sa

revision: str = "005"
down_revision: str = "004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tax_filings", sa.Column("deleted_at", sa.DateTime, nullable=True))
    op.create_index("idx_tax_filing_active", "tax_filings", ["user_id", "assessment_year", "deleted_at"])


def downgrade() -> None:
    op.drop_index("idx_tax_filing_active", table_name="tax_filings")
    op.drop_column("tax_filings", "deleted_at")
