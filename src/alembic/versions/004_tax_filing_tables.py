"""Add tax_filings and tax_documents tables.

Revision ID: 004
Revises: 003
Create Date: 2026-06-17
"""
from alembic import op
import sqlalchemy as sa

revision: str = "004"
down_revision: str = "003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tax_filings",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("assessment_year", sa.String, nullable=False),
        sa.Column("status", sa.String, nullable=False, server_default="draft"),
        sa.Column("data", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.UniqueConstraint("user_id", "assessment_year", name="uq_tax_filing_user_ay"),
    )
    op.create_index("idx_tax_filing_user_ay", "tax_filings", ["user_id", "assessment_year"])

    op.create_table(
        "tax_documents",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("assessment_year", sa.String, nullable=False),
        sa.Column("filename", sa.String, nullable=False),
        sa.Column("doc_type", sa.String, nullable=False),
        sa.Column("extraction_json", sa.JSON, server_default="{}"),
        sa.Column("confidence", sa.Float, server_default="0.0"),
        sa.Column("uploaded_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.create_index("idx_tax_doc_user_ay", "tax_documents", ["user_id", "assessment_year"])


def downgrade() -> None:
    op.drop_index("idx_tax_doc_user_ay", table_name="tax_documents")
    op.drop_table("tax_documents")
    op.drop_index("idx_tax_filing_user_ay", table_name="tax_filings")
    op.drop_table("tax_filings")
