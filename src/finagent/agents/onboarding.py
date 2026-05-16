"""Profile data extraction utilities — legacy compatibility shim.

After Milestone D cutover, LLM-based extraction (extract_profile_data) has been
removed. Profile collection from chat is now performed exclusively by the ACP
agent calling the `profile_collect` MCP tool.

This module retains only the `apply_extractions` re-export so that existing
callers (tests, reddit tool) can continue importing from this path without
change. The real implementation lives in `finagent.storage.profile_extraction_ops`.

Validates: Requirement 16.1, 11.2, 16.5
"""

from finagent.storage.profile_extraction_ops import apply_extractions as _storage_apply
from finagent.storage import load_profile
from finagent.models.profile import UserProfile


def apply_extractions(profile: UserProfile, extractions: dict) -> bool:
    """Apply extracted data to profile. Returns True if anything changed.

    Delegates to the storage layer's apply_extractions which handles all
    persistence logic. This wrapper maintains the legacy interface that
    accepts a UserProfile object and mutates it in-place for callers that
    hold a reference.
    """
    changed = _storage_apply(profile.user_id, extractions)
    if changed:
        # Refresh the in-memory profile object so callers see the updates
        refreshed = load_profile(profile.user_id)
        if refreshed:
            for attr in vars(refreshed):
                if not attr.startswith("_"):
                    setattr(profile, attr, getattr(refreshed, attr))
    return changed
