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

# NAV cache
from finagent.storage.nav_ops import get_cached_nav, save_cached_nav

# Alias for backward compatibility
save_nav_cache = save_cached_nav

# Snapshot operations
from finagent.storage.snapshot_ops import save_snapshot, get_latest_snapshot, clear_snapshots

# Conversation operations
from finagent.storage.conversation_ops import save_message, load_conversation, clear_conversation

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
    # NAV
    "get_cached_nav", "save_cached_nav",
    # Snapshots
    "save_snapshot", "get_latest_snapshot",
    # Conversations
    "save_message", "load_conversation", "clear_conversation",
]
