"""MCP tool: profile_collect — persist structured profile and asset data.

Successor to actions/collect_profile_data.py and the LLM extraction inside
agents/onboarding.py::extract_profile_data. This tool accepts already-structured
data that the agent supplies (the agent does the extraction via its own
reasoning) and persists it via the storage layer.

Tool body MUST NOT call any LLM (R16 #5).

Validates: Requirement 5.3, 5.5, 16.1, 16.5
"""

import logging

from finagent.mcp_server.context import CallContext, resolve_context_from_env, _make_error_response
from finagent.mcp_server.server import mcp
from finagent.storage import apply_extractions, apply_card_data

log = logging.getLogger("finagent.mcp_server.tools.profile_collect")
_base_log = logging.getLogger("finagent.mcp_server.tools.profile_collect")


# ---------------------------------------------------------------------------
# Internal implementation
# ---------------------------------------------------------------------------

def _profile_collect_impl(
    ctx: CallContext,
    profile_fields: dict | None,
    assets: list[dict] | None,
    loans: list[dict] | None,
    card_type: str | None,
) -> dict:
    """Core implementation — persists structured profile data.

    Handles two modes:
    1. General extraction mode: profile_fields contains scalar fields and/or
       nested asset lists (mf_sips, fds, gold, real_estate, etc.) that are
       applied via apply_extractions.
    2. Card mode: card_type + assets[0] as prefill data for a specific asset
       type, applied via apply_card_data.
    """
    # Build the extractions dict from all inputs
    extractions: dict = {}

    # Merge profile_fields (scalar fields + nested lists like mf_sips, fds, etc.)
    if profile_fields is not None and isinstance(profile_fields, dict):
        extractions.update(profile_fields)

    # Merge loans if provided separately
    if loans and isinstance(loans, list):
        extractions["loans"] = loans

    # Card-type mode: persist a specific asset type with structured data
    if card_type:
        # In card mode, use the first item from assets as the prefill data,
        # or fall back to profile_fields as the data dict
        prefill = {}
        if assets and isinstance(assets, list) and len(assets) > 0:
            prefill = assets[0] if isinstance(assets[0], dict) else {}
        elif profile_fields and isinstance(profile_fields, dict):
            prefill = profile_fields

        result = apply_card_data(ctx.user_id, card_type, prefill)

        if not result.get("saved"):
            return {
                "error": True,
                "error_type": "validation_error",
                "message": result.get("message", "Could not save card data."),
            }

        ctx.log.info(
            "Profile card saved: card_type=%s",
            card_type,
        )
        return {
            "agent_summary": f"✅ {result['message']}",
            "ui_data": {"card_type": card_type, "data": result.get("data")},
            "ui_component": "profile_card_saved",
        }

    # General extraction mode: apply all structured fields
    if not extractions and not assets and not loans:
        return {
            "error": True,
            "error_type": "validation_error",
            "message": "No data provided. Supply profile_fields, assets, or loans.",
        }

    # Handle assets list: each item should have an "asset_type" or "type" key
    # to route to the correct storage section
    if assets and isinstance(assets, list):
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            asset_type = asset.get("asset_type") or asset.get("type", "")
            if asset_type:
                # Route to the appropriate list in extractions
                _ASSET_TYPE_MAP = {
                    "mf": "mf_sips",
                    "mutual_fund": "mf_sips",
                    "fd": "fds",
                    "fixed_deposit": "fds",
                    "gold": "gold",
                    "realestate": "real_estate",
                    "real_estate": "real_estate",
                }
                list_key = _ASSET_TYPE_MAP.get(asset_type)
                if list_key:
                    extractions.setdefault(list_key, []).append(asset)
                else:
                    # For types like esop, epf_ppf, nps — use apply_card_data
                    apply_card_data(ctx.user_id, asset_type, asset)

    changed = apply_extractions(ctx.user_id, extractions)

    if changed:
        # Summarize what was saved
        saved_fields = []
        scalar_keys = [
            k for k in extractions
            if k not in ("mf_sips", "fds", "gold", "real_estate", "loans", "_pending")
            and not k.startswith("esop_")
            and k not in ("epf_balance", "ppf_balance", "epf_contribution", "ppf_contribution")
            and k not in ("nps_balance", "nps_contribution")
        ]
        if scalar_keys:
            saved_fields.append(f"profile fields ({', '.join(scalar_keys[:5])}{'...' if len(scalar_keys) > 5 else ''})")
        if extractions.get("mf_sips"):
            saved_fields.append(f"{len(extractions['mf_sips'])} MF SIP(s)")
        if extractions.get("fds"):
            saved_fields.append(f"{len(extractions['fds'])} FD(s)")
        if extractions.get("gold"):
            saved_fields.append(f"{len(extractions['gold'])} gold holding(s)")
        if extractions.get("real_estate"):
            saved_fields.append(f"{len(extractions['real_estate'])} property(ies)")
        if extractions.get("loans"):
            saved_fields.append(f"{len(extractions['loans'])} loan(s)")
        if any(k.startswith("esop_") for k in extractions):
            saved_fields.append("ESOP data")
        if any(k in extractions for k in ("epf_balance", "ppf_balance", "epf_contribution", "ppf_contribution")):
            saved_fields.append("EPF/PPF data")
        if any(k in extractions for k in ("nps_balance", "nps_contribution")):
            saved_fields.append("NPS data")

        summary = "✅ Profile updated: " + ", ".join(saved_fields) if saved_fields else "✅ Profile updated."
        ctx.log.info("Profile updated with extractions")
    else:
        summary = "No new data to save — profile already up to date."

    return {
        "agent_summary": summary,
        "ui_data": None,
        "ui_component": None,
    }


# ---------------------------------------------------------------------------
# MCP tool registration
# ---------------------------------------------------------------------------

@mcp.tool(
    description=(
        "Persist structured financial profile data extracted from the conversation. "
        "Use this tool when the user volunteers personal, income, expense, insurance, "
        "tax, or asset information (FDs, gold, real estate, ESOPs, EPF/PPF, NPS, MF "
        "SIPs, loans) and you have extracted the structured fields from their message. "
        "Do NOT use this tool to query or display existing profile data — that is "
        "already in the context. Parameters: profile_fields for scalar data (name, "
        "age, income, expenses, etc.), assets for structured asset items, loans for "
        "loan entries, card_type to target a specific asset category."
    )
)
def profile_collect(
    user_id: int,
    profile_fields: dict | None = None,
    assets: list[dict] | None = None,
    loans: list[dict] | None = None,
    card_type: str | None = None,
) -> dict:
    """Persist structured financial profile data extracted from the conversation.

    Use this tool when the user volunteers personal, income, expense, insurance,
    tax, or asset information (FDs, gold, real estate, ESOPs, EPF/PPF, NPS, MF
    SIPs, loans) and you have extracted the structured fields from their message.
    Do NOT use this tool to query or display existing profile data — that is
    already available in the user's profile context injected each turn.

    Do NOT call this tool speculatively or with empty data. Only call it when
    the user has explicitly shared financial information that should be saved.

    Parameters:
    - profile_fields: Dict of scalar profile fields to save (e.g. {"monthly_income":
      285000, "age": 30, "occupation": "Software Engineer"}). Also accepts nested
      lists: mf_sips, fds, gold, real_estate under their standard keys.
    - assets: List of asset dicts, each with an "asset_type" key (fd, gold,
      realestate, esop, epf_ppf, nps, mf, stocks) and the asset's fields.
    - loans: List of loan dicts with keys: loan_type, principal, rate, emi,
      remaining_months.
    - card_type: When set, operates in card mode — saves a single asset type.
      The data comes from assets[0] or profile_fields. Valid types: fd,
      realestate, gold, esop, loan, epf_ppf, nps, stocks, insurance, tax, mf.
    """
    # Authenticate via environment
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        _base_log.warning("Auth rejected: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    # Execute tool body with error handling
    try:
        return _profile_collect_impl(ctx, profile_fields, assets, loans, card_type)
    except Exception as exc:
        _base_log.error(
            "Unhandled exception in profile_collect (user_id=%s): %s",
            ctx.user_id, str(exc),
        )
        return _make_error_response(
            "tool_error",
            "Internal error in profile_collect. The operation could not be completed.",
        )
