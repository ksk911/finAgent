"""Storage layer — sync SQLAlchemy ORM with modular operations."""

# Database infrastructure
from finagent.storage.database import get_session, get_engine, init_db, reset_engine, close_engine

# User operations
from finagent.storage.user_ops import (
    get_or_create_user, get_user_name, get_user_access_status,
    set_user_access_status, list_waitlist_users,
    redeem_invite_code, create_invite_codes, list_invite_codes,
)

# Asset operations (unified asset layer)
from finagent.storage.asset_ops import (
    reconcile_and_save, load_mf_assets, clear_mf_assets,
    save_assets, load_assets, clear_assets,
)

# Legacy holding operations
from finagent.storage.holding_ops import save_holdings, load_holdings, clear_holdings

# Goal operations
from finagent.storage.goal_ops import save_goal, load_goals, delete_goal, clear_goals

# Profile operations
from finagent.storage.profile_ops import save_profile, load_profile, update_profile, clear_profile

# Profile extraction persistence (structural helpers — no LLM)
from finagent.storage.profile_extraction_ops import (
    apply_extractions, apply_extractions_to_profile, apply_card_data,
)

# NAV cache
from finagent.storage.nav_ops import get_cached_nav, save_cached_nav

# Alias for backward compatibility
save_nav_cache = save_cached_nav

# Snapshot operations
from finagent.storage.snapshot_ops import save_snapshot, get_latest_snapshot, clear_snapshots

# Conversation operations (new multi-conversation API)
from finagent.storage.conversation_ops import (
    create_conversation, list_conversations, get_conversation,
    set_acp_session_id, archive_conversation, touch_conversation,
)

# Message operations (new conversation-keyed API)
from finagent.storage.message_ops import (
    save_message, load_messages, last_messages_for_user,
    get_active_conversation, clear_messages, clear_conversations,
)

# Evaluation operations (human feedback on agent responses)
from finagent.storage.eval_ops import (
    save_evaluation, load_evaluations, export_evaluations_to_json,
)

# Tax filing operations
from finagent.storage.tax_ops import (
    save_tax_filing, get_tax_filing, save_tax_document,
    list_tax_documents, update_filing_status,
)

__all__ = [
    # Database
    "get_session", "get_engine", "init_db", "reset_engine", "close_engine",
    # Users
    "get_or_create_user", "get_user_name", "get_user_access_status",
    "set_user_access_status", "list_waitlist_users",
    "redeem_invite_code", "create_invite_codes", "list_invite_codes",
    # Assets
    "reconcile_and_save", "load_mf_assets", "clear_mf_assets",
    "save_assets", "load_assets", "clear_assets",
    # Holdings
    "save_holdings", "load_holdings", "clear_holdings",
    # Goals
    "save_goal", "load_goals", "delete_goal", "clear_goals",
    # Profile
    "save_profile", "load_profile", "update_profile", "clear_profile",
    # Profile extraction persistence
    "apply_extractions", "apply_extractions_to_profile", "apply_card_data",
    # NAV
    "get_cached_nav", "save_cached_nav",
    # Snapshots
    "save_snapshot", "get_latest_snapshot", "clear_snapshots",
    # Conversations
    "create_conversation", "list_conversations", "get_conversation",
    "set_acp_session_id", "archive_conversation", "touch_conversation",
    # Messages (new API — conversation-keyed)
    "save_message", "load_messages", "last_messages_for_user",
    "get_active_conversation", "clear_messages", "clear_conversations",
    # Evaluations
    "save_evaluation", "load_evaluations", "export_evaluations_to_json",
    # Tax filing
    "save_tax_filing", "get_tax_filing", "save_tax_document",
    "list_tax_documents", "update_filing_status",
]
