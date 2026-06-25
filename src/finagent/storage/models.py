"""SQLAlchemy ORM models for all database tables."""
from datetime import datetime

from sqlalchemy import (
    Column, Integer, String, Float, Text, DateTime, JSON, ForeignKey, Index, UniqueConstraint, desc
)
from sqlalchemy.orm import declarative_base, relationship
from sqlalchemy.sql import func

Base = declarative_base()


class User(Base):
    """User accounts (Google OAuth)."""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    google_id = Column(String, unique=True, nullable=False)
    email = Column(String)
    name = Column(String)
    picture = Column(String)
    access_status = Column(String, default="waitlist")
    created_at = Column(DateTime, default=func.now())

    holdings = relationship("Holding", back_populates="user")
    goals = relationship("Goal", back_populates="user")
    assets = relationship("UserAsset", back_populates="user")
    conversations = relationship("Conversation", back_populates="user")
    messages = relationship("Message", back_populates="user")
    snapshots = relationship("UserSnapshot", back_populates="user")
    profile = relationship("UserProfile", back_populates="user", uselist=False)


class InviteCode(Base):
    """Invite codes for waitlist access."""
    __tablename__ = "invite_codes"

    code = Column(String, primary_key=True)
    created_at = Column(DateTime, default=func.now())
    max_uses = Column(Integer, default=1)
    used_count = Column(Integer, default=0)
    note = Column(String, default="")


class Holding(Base):
    """Legacy MF holdings table (migrated to user_assets)."""
    __tablename__ = "holdings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    folio = Column(String)
    scheme_name = Column(String)
    data = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=func.now())

    user = relationship("User", back_populates="holdings")

    __table_args__ = (
        UniqueConstraint("user_id", "folio", "scheme_name", name="uq_holdings_user_folio_scheme"),
    )


class NAVCache(Base):
    """Cached NAV data with 24h TTL."""
    __tablename__ = "nav_cache"

    amfi_code = Column(String, primary_key=True)
    nav = Column(Float)
    expense_ratio = Column(Float, default=0)
    scheme_name = Column(String)
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())


class NAVHistory(Base):
    """Historical NAV data for funds."""
    __tablename__ = "nav_history"

    amfi_code = Column(String, primary_key=True)
    date = Column(String, primary_key=True)
    nav = Column(Float)


class NAVHistoryMeta(Base):
    """Metadata tracking when NAV history was last fetched."""
    __tablename__ = "nav_history_meta"

    amfi_code = Column(String, primary_key=True)
    last_fetched = Column(String)


class Goal(Base):
    """User financial goals."""
    __tablename__ = "goals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    name = Column(String, nullable=False)
    template = Column(String, nullable=False)
    target_amount = Column(Float, nullable=False)
    target_date = Column(String, nullable=False)
    linked_folios = Column(JSON, default=list)
    growth_rate = Column(Float, default=0.10)
    status = Column(String, default="active")
    description = Column(Text, default="")
    created_at = Column(DateTime, default=func.now())

    user = relationship("User", back_populates="goals")


class UserProfile(Base):
    """Legacy user profile table (migrated to user_assets)."""
    __tablename__ = "user_profiles"

    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    data = Column(JSON, nullable=False)
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    user = relationship("User", back_populates="profile")


class Conversation(Base):
    """A chat thread between a user and the agent.

    One user can have many conversations. Each conversation is backed by exactly
    one ACP session over its lifetime; ``acp_session_id`` is NULL until the first
    turn lands and Kiro_CLI returns a session id.
    """
    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    acp_session_id = Column(String, nullable=True)  # kiro-cli sessionId; NULL until first turn
    title = Column(String, nullable=True)
    context_hash = Column(String, nullable=True)    # SHA1 of last primed context; NULL = never primed
    created_at = Column(DateTime, default=func.now())
    last_message_at = Column(DateTime, nullable=True)
    archived_at = Column(DateTime, nullable=True)  # soft delete

    user = relationship("User", back_populates="conversations")
    messages = relationship(
        "Message", back_populates="conversation", order_by="Message.created_at"
    )

    __table_args__ = (
        # last_message_at DESC matches the design: most recent threads first.
        Index(
            "idx_conversations_user",
            "user_id",
            "archived_at",
            desc("last_message_at"),
        ),
    )


class Message(Base):
    """A single turn in a Conversation (user, assistant, or tool record).

    Renamed from the legacy ``Conversation`` ORM (which was actually a messages
    table). The physical table is now ``messages`` and rows carry a
    ``conversation_id`` foreign key.
    """
    __tablename__ = "messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    # NOTE: conversation_id is declared nullable here to keep the ORM importable
    # during the migration window (Task 2 backfills existing rows and then
    # alters the column to NOT NULL at the SQL level). Once the migration ships
    # and rows are backfilled, a follow-up flips ``nullable`` to False here.
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)
    role = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    meta = Column("metadata", JSON, default=dict)
    created_at = Column(DateTime, default=func.now())

    user = relationship("User", back_populates="messages")
    conversation = relationship("Conversation", back_populates="messages")

    __table_args__ = (
        Index("idx_messages_conversation", "conversation_id", "created_at"),
    )


class UserSnapshot(Base):
    """Financial profile snapshots."""
    __tablename__ = "user_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    snapshot = Column(Text, nullable=False)
    trigger = Column(String, nullable=False, default="onboarding")
    created_at = Column(DateTime, default=func.now())

    user = relationship("User", back_populates="snapshots")

    __table_args__ = (
        Index("idx_snap_user", "user_id", "created_at"),
    )


class Evaluation(Base):
    """Human evaluation of an agent response for quality tracking."""
    __tablename__ = "evaluations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    message_id = Column(Integer, nullable=True)  # FK to messages.id if available
    conversation_id = Column(Integer, nullable=True)
    query = Column(Text, nullable=False)
    response = Column(Text, nullable=False)
    domain = Column(String, nullable=False, default="general")  # nps, mf, goals, insurance, etc.
    evaluation = Column(JSON, nullable=False)  # segment verdicts + notes
    fix_target = Column(Text, default="")
    expected = Column(Text, default="")
    evaluator = Column(String, default="")
    created_at = Column(DateTime, default=func.now())

    __table_args__ = (
        Index("idx_eval_domain", "domain", "created_at"),
    )


class TaxFilingRecord(Base):
    """Persisted tax filing for a user for one assessment year."""
    __tablename__ = "tax_filings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    assessment_year = Column(String, nullable=False)  # "2026-27"
    status = Column(String, nullable=False, default="draft")
    data = Column(JSON, nullable=False)  # Full TaxFiling serialized
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())
    deleted_at = Column(DateTime, nullable=True, default=None)

    __table_args__ = (
        UniqueConstraint("user_id", "assessment_year", name="uq_tax_filing_user_ay"),
        Index("idx_tax_filing_user_ay", "user_id", "assessment_year"),
        Index("idx_tax_filing_active", "user_id", "assessment_year", "deleted_at"),
    )


class TaxDocumentRecord(Base):
    """Uploaded tax document metadata and extraction results."""
    __tablename__ = "tax_documents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    assessment_year = Column(String, nullable=False)
    filename = Column(String, nullable=False)
    doc_type = Column(String, nullable=False)  # form16, bank_interest, mf_cg, stock_pnl, ais
    extraction_json = Column(JSON, default=dict)
    confidence = Column(Float, default=0.0)
    uploaded_at = Column(DateTime, default=func.now())
    shelved_at = Column(DateTime, nullable=True, default=None)  # set on clear-filing

    __table_args__ = (
        Index("idx_tax_doc_user_ay", "user_id", "assessment_year"),
        Index("idx_tax_doc_active", "user_id", "assessment_year", "shelved_at"),
    )


class UserAsset(Base):
    """Unified asset storage for all financial data types."""
    __tablename__ = "user_assets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    asset_type = Column(String, nullable=False)
    data = Column(JSON, nullable=False)
    source = Column(String, default="declared")
    source_detail = Column(String, default="chat")
    verified_at = Column(DateTime)
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    user = relationship("User", back_populates="assets")

    __table_args__ = (
        Index("idx_assets_user", "user_id", "asset_type"),
    )
