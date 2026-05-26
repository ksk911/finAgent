"""MCP tool: goal_manage — consolidated CRUD for financial goals.

Consolidates the legacy create_goal, update_goal, and link_asset_to_goal
actions into a single MCP tool with an `action` parameter.

Validates: Requirement 5.2, 5.3, 5.4, 5.7, 16.1
"""

import logging
from difflib import SequenceMatcher
from typing import Literal

from finagent.mcp_server.context import CallContext, resolve_context_from_env, _make_error_response
from finagent.mcp_server.server import mcp
from finagent.models.goal import Goal, GOAL_TEMPLATES
from finagent.analytics.goal_calculator import calculate_goal
from finagent.storage import (
    load_goals,
    load_profile,
    save_goal,
    delete_goal,
    load_assets,
    load_mf_assets,
)

log = logging.getLogger("finagent.mcp_server.tools.goal_manage")
_base_log = logging.getLogger("finagent.mcp_server.tools.goal_manage")

# ---------------------------------------------------------------------------
# Template matching (lifted from actions/create_goal.py)
# ---------------------------------------------------------------------------

_TEMPLATE_KEYWORDS = {
    "retirement": ["retire", "retirement"],
    "house": ["house", "home", "flat", "apartment", "property"],
    "education": ["education", "college", "school", "study"],
    "car": ["car", "vehicle", "bike"],
    "marriage": ["marriage", "wedding"],
    "emergency": ["emergency", "rainy day"],
    "travel": ["travel", "vacation", "trip", "holiday"],
}


def _match_template(name: str) -> str:
    name_lower = name.lower()
    for template, keywords in _TEMPLATE_KEYWORDS.items():
        if any(kw in name_lower for kw in keywords):
            return template
    return "custom"


# ---------------------------------------------------------------------------
# Asset type aliases (lifted from actions/link_asset_to_goal.py)
# ---------------------------------------------------------------------------

VALID_ASSET_TYPES = {"fd", "gold", "epf_ppf", "nps", "esop", "realestate", "mf"}
TYPE_ALIASES = {
    "pf": "epf_ppf", "epf": "epf_ppf", "ppf": "epf_ppf",
    "property": "realestate", "real_estate": "realestate",
    "fixed_deposit": "fd", "fixed deposit": "fd", "rsu": "esop",
    "mutual_fund": "mf", "mutual_funds": "mf", "mutual fund": "mf",
    "mutual funds": "mf", "sip": "mf", "real estate": "realestate",
}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _calc_from_profile(template: str, params: dict, user_id: int) -> dict | None:
    """Build calculator kwargs from params + profile, then compute.

    Lifted verbatim from actions/create_goal.py.
    """
    profile = load_profile(user_id) if user_id and user_id > 0 else None
    age = profile.age if profile else 0
    expenses = (
        profile.total_monthly_expenses or profile.monthly_expenses
        if profile
        else 0
    )

    if template == "retirement":
        if not expenses or not age:
            return None
        return calculate_goal(
            "retirement",
            monthly_expenses=expenses,
            current_age=age,
            retirement_age=int(params.get("retirement_age") or 60),
        )
    elif template == "emergency":
        if not expenses:
            return None
        return calculate_goal("emergency", monthly_expenses=expenses)
    elif template in ("house", "car", "education", "marriage"):
        current_cost = params.get("current_cost")
        years_until = params.get("years_until")
        if not current_cost or not years_until:
            return None
        cost_key = "current_price" if template in ("house", "car") else "current_cost"
        kwargs = {cost_key: int(current_cost), "years_until": int(years_until)}
        if template == "house":
            kwargs["down_payment_pct"] = 0.20
        return calculate_goal(template, **kwargs)
    return None


def _asset_value(item: dict) -> float:
    """Extract monetary value from a user_asset item.

    Lifted from finagent.api.goals._asset_value to avoid cross-layer import.
    """
    _ASSET_VALUE_FIELDS = {
        "fd": "amount",
        "gold": "current_value",
        "epf_ppf": None,  # special handling below
        "nps": "current_value",
        "esop": "current_value",
        "realestate": "current_value",
    }
    at = item.get("asset_type", "")
    if at == "epf_ppf":
        return float(item.get("epf_balance", 0) or 0) + float(
            item.get("ppf_balance", 0) or 0
        )
    field_name = _ASSET_VALUE_FIELDS.get(at)
    return float(item.get(field_name, 0) or 0) if field_name else 0


# ---------------------------------------------------------------------------
# Action handlers
# ---------------------------------------------------------------------------

def _handle_create(ctx: CallContext, params: dict) -> dict:
    """Create a financial goal. Logic lifted from actions/create_goal.py."""
    name = (params.get("goal_name") or "").strip()
    if not name:
        return {"error": True, "error_type": "validation_error", "message": "Missing goal_name"}

    template = _match_template(name)

    # Try calculator first for standard goals
    calc_result = _calc_from_profile(template, params, ctx.user_id)

    if calc_result and "error" not in calc_result:
        target_amount = calc_result["target_amount"]
        target_date = calc_result.get("target_date") or params.get("target_date") or ""
        breakdown = calc_result.get("breakdown")
        description = calc_result.get("description", "")
    else:
        # Fallback: use agent-provided amount (custom/travel or missing profile data)
        target_amount = int(params.get("target_amount") or 0)
        target_date = params.get("target_date") or ""
        breakdown = None
        description = ""

    # Ensure target_date is never empty — DB has NOT NULL constraint
    if not target_date:
        from datetime import date, timedelta
        target_date = (date.today() + timedelta(days=365)).strftime("%Y-%m-%d")

    if target_amount <= 0:
        return {
            "error": True,
            "error_type": "validation_error",
            "message": (
                "Could not calculate target. Need more info — "
                "expenses, age, or a target_amount."
            ),
        }

    goal = Goal(
        user_id=ctx.user_id,
        name=name,
        template=template,
        target_amount=target_amount,
        target_date=target_date,
        description=description,
    )
    goal_id = save_goal(goal)
    ctx.log.info(
        "Goal created: %s (id=%s) target=₹%s template=%s calculated=%s",
        name, goal_id, f"{target_amount:,}", template,
        "yes" if calc_result else "no",
    )

    tmpl = GOAL_TEMPLATES.get(template, {})
    ui_data = {
        "goal_id": goal_id,
        "name": name,
        "template": template,
        "label": tmpl.get("label", "⚙️ Custom"),
        "target_amount": target_amount,
        "target_date": target_date,
        "growth_rate": goal.growth_rate,
        "description": description,
    }
    if breakdown:
        ui_data["breakdown"] = breakdown

    msg = f"Goal '{name}' created — ₹{target_amount:,.0f} by {target_date}."
    if description:
        msg += f"\n\n📐 {description}"
    elif breakdown:
        details = ", ".join(f"{k}: {v}" for k, v in breakdown.items())
        msg += f"\n📊 Assumptions: {details}"

    return {
        "agent_summary": msg,
        "ui_data": ui_data,
        "ui_component": "goal_card",
    }


def _handle_update(ctx: CallContext, params: dict) -> dict:
    """Update an existing goal. Logic lifted from actions/update_goal.py."""
    goal_id = int(params.get("goal_id") or 0)
    if not goal_id:
        return {"error": True, "error_type": "validation_error", "message": "goal_id is required for update"}

    goals = load_goals(ctx.user_id)
    goal = next((g for g in goals if g.id == goal_id), None)
    if not goal:
        return {"error": True, "error_type": "not_found", "message": f"Goal #{goal_id} not found"}

    changed = []
    new_name = params.get("goal_name")
    if new_name and new_name != goal.name:
        goal.name = new_name
        changed.append("name")

    new_amount = params.get("target_amount")
    if new_amount:
        new_amt = int(new_amount)
        if new_amt != goal.target_amount:
            goal.target_amount = new_amt
            changed.append("target_amount")

    new_date = params.get("target_date")
    if new_date and new_date != goal.target_date:
        goal.target_date = new_date
        changed.append("target_date")

    save_goal(goal)
    ctx.log.info("Goal updated: %s (id=%s) changed=%s", goal.name, goal_id, changed)

    tmpl = GOAL_TEMPLATES.get(goal.template, {})
    ui_data = {
        "goal_id": goal_id,
        "name": goal.name,
        "template": goal.template,
        "label": tmpl.get("label", "⚙️ Custom"),
        "target_amount": goal.target_amount,
        "target_date": goal.target_date,
        "growth_rate": goal.growth_rate,
    }

    return {
        "agent_summary": f"Goal '{goal.name}' updated — ₹{goal.target_amount:,.0f} by {goal.target_date}.",
        "ui_data": ui_data,
        "ui_component": "goal_card",
    }


def _handle_link(ctx: CallContext, params: dict) -> dict:
    """Link an asset to a goal. Logic lifted from actions/link_asset_to_goal.py."""
    goal_name = (params.get("goal_name") or "").strip().lower()
    asset_type = (params.get("link_asset_type") or "").strip().lower()
    asset_type = TYPE_ALIASES.get(asset_type, asset_type)
    match_kw = (params.get("link_asset_id") or "").strip().lower()
    # pct is not in the task's parameter list but the original action supports it;
    # default to 100 for full allocation.
    pct = 100

    if not goal_name:
        return {"error": True, "error_type": "validation_error", "message": "goal_name is required for link"}

    if asset_type not in VALID_ASSET_TYPES:
        return {
            "error": True,
            "error_type": "validation_error",
            "message": f"Unknown asset type '{asset_type}'. Use: {', '.join(sorted(VALID_ASSET_TYPES))}",
        }

    # Find goal by fuzzy name match
    goals = load_goals(ctx.user_id)
    goal = next((g for g in goals if goal_name in g.name.lower()), None)
    if not goal:
        return {
            "error": True,
            "error_type": "not_found",
            "message": f"No goal matching '{goal_name}'. Create it first.",
        }

    # MF linking
    if asset_type == "mf":
        return _link_mf(ctx, goal, match_kw, pct)

    # Non-MF asset linking
    items = load_assets(ctx.user_id, asset_type)
    if not items:
        return {
            "error": True,
            "error_type": "not_found",
            "message": f"No {asset_type} assets found in your profile.",
        }

    # Match specific asset if keyword provided
    if match_kw and len(items) > 1:
        matched = next((i for i in items if match_kw in str(i).lower()), items[0])
    else:
        matched = items[0]

    asset_id = matched.get("id", 0)
    link = {"asset_type": asset_type, "asset_id": asset_id, "pct": pct}

    # Check not already linked
    for lf in goal.linked_folios:
        if (
            isinstance(lf, dict)
            and lf.get("asset_type") == asset_type
            and lf.get("asset_id") == asset_id
        ):
            return {
                "agent_summary": f"This {asset_type} is already linked to '{goal.name}'.",
                "ui_data": None,
                "ui_component": None,
            }

    goal.linked_folios.append(link)
    save_goal(goal)

    val = _asset_value(matched)
    ctx.log.info("Linked %s (id=%s) to goal '%s' at %s%%", asset_type, asset_id, goal.name, pct)

    return {
        "agent_summary": f"Linked {asset_type} (₹{val:,.0f}) to '{goal.name}' at {pct}% allocation.",
        "ui_data": None,
        "ui_component": None,
    }


def _link_mf(ctx: CallContext, goal: Goal, match_kw: str, pct: int) -> dict:
    """Link a mutual fund to a goal — unified read from load_mf_assets.

    Lifted from actions/link_asset_to_goal.py::_link_mf.
    """
    holdings = load_mf_assets(ctx.user_id)
    if not holdings:
        return {
            "error": True,
            "error_type": "not_found",
            "message": "No mutual fund holdings found. Upload CAS or declare MFs via chat first.",
        }

    matched = None
    if match_kw:
        # Exact substring first
        matched = next((h for h in holdings if match_kw in h.scheme_name.lower()), None)
        # Fuzzy match fallback
        if not matched:
            kw = match_kw.split(" - ")[0].strip()
            for h in holdings:
                sn = h.scheme_name.lower().split(" - ")[0].strip()
                if (
                    sn.startswith(kw)
                    or kw.startswith(sn)
                    or SequenceMatcher(None, sn, kw).ratio() > 0.7
                ):
                    matched = h
                    break
    else:
        matched = holdings[0]

    if not matched:
        names = ", ".join(h.scheme_name for h in holdings[:5])
        return {
            "error": True,
            "error_type": "not_found",
            "message": f"No mutual fund matching '{match_kw}'. Available: {names}",
        }

    folio_key = (
        f"{matched.folio}/{matched.scheme_name}" if matched.folio else matched.scheme_name
    )
    for lf in goal.linked_folios:
        if isinstance(lf, dict) and lf.get("folio") == folio_key:
            return {
                "agent_summary": f"'{matched.scheme_name}' is already linked to '{goal.name}'.",
                "ui_data": None,
                "ui_component": None,
            }

    goal.linked_folios.append({"folio": folio_key, "pct": pct})
    save_goal(goal)
    ctx.log.info("Linked MF '%s' to goal '%s' at %s%%", matched.scheme_name, goal.name, pct)

    return {
        "agent_summary": (
            f"Linked {matched.scheme_name} (₹{matched.current_value:,.0f}) "
            f"to '{goal.name}' at {pct}% allocation."
        ),
        "ui_data": None,
        "ui_component": None,
    }


def _handle_delete(ctx: CallContext, params: dict) -> dict:
    """Delete a goal by ID."""
    goal_id = int(params.get("goal_id") or 0)
    if not goal_id:
        return {"error": True, "error_type": "validation_error", "message": "goal_id is required for delete"}

    deleted = delete_goal(goal_id, ctx.user_id)
    if not deleted:
        return {"error": True, "error_type": "not_found", "message": f"Goal #{goal_id} not found or not owned by you."}

    ctx.log.info("Goal deleted: id=%s", goal_id)
    return {
        "agent_summary": f"Goal #{goal_id} deleted.",
        "ui_data": None,
        "ui_component": None,
    }


# ---------------------------------------------------------------------------
# MCP tool registration
# ---------------------------------------------------------------------------

def _goal_manage_impl(
    ctx: CallContext,
    action: str,
    goal_id: int | None,
    goal_name: str | None,
    target_amount: int | None,
    target_date: str | None,
    current_cost: int | None,
    years_until: int | None,
    retirement_age: int | None,
    link_asset_type: str | None,
    link_asset_id: str | None,
) -> dict:
    """Core implementation — dispatches to the appropriate action handler."""
    params = {
        "goal_id": goal_id,
        "goal_name": goal_name,
        "target_amount": target_amount,
        "target_date": target_date,
        "current_cost": current_cost,
        "years_until": years_until,
        "retirement_age": retirement_age,
        "link_asset_type": link_asset_type,
        "link_asset_id": link_asset_id,
    }

    if action == "create":
        return _handle_create(ctx, params)
    elif action == "update":
        return _handle_update(ctx, params)
    elif action == "link":
        return _handle_link(ctx, params)
    elif action == "delete":
        return _handle_delete(ctx, params)
    else:
        return {
            "error": True,
            "error_type": "validation_error",
            "message": f"Unknown action '{action}'. Use: create, update, link, delete.",
        }


@mcp.tool(
    description=(
        "Manage financial goals: create, update, link assets, or delete. "
        "Use this tool when the user wants to set up a new financial goal "
        "(retirement, house, education, car, marriage, emergency, travel, or "
        "custom), modify an existing goal's target or date, link an investment "
        "asset to a goal for progress tracking, or remove a goal they no longer "
        "need. Do NOT use this tool for querying goal progress or listing goals "
        "— that information is already in the user's profile context."
    )
)
def goal_manage(
    user_id: int,
    action: str,
    goal_id: int | None = None,
    goal_name: str | None = None,
    target_amount: int | None = None,
    target_date: str | None = None,
    current_cost: int | None = None,
    years_until: int | None = None,
    retirement_age: int | None = None,
    link_asset_type: str | None = None,
    link_asset_id: str | None = None,
) -> dict:
    """Manage financial goals: create, update, link assets, or delete.

    Use this tool when the user wants to set up a new financial goal (retirement,
    house, education, car, marriage, emergency, travel, or custom), modify an
    existing goal's target or date, link an investment asset to a goal for
    progress tracking, or remove a goal they no longer need.

    Do NOT use this tool for querying goal progress or listing goals — that
    information is already in the user's profile context. Only call this when
    the user explicitly wants to create, change, link, or delete a goal.

    Parameters:
    - action: One of "create", "update", "link", "delete".
    - goal_id: Required for update and delete. The numeric ID of the goal.
    - goal_name: Required for create and link. The name of the goal (e.g.
      "Retirement", "Dream house"). For link, matches against existing goals.
    - target_amount: Target corpus in INR. For standard goals (retirement,
      house, etc.) the calculator computes this — only pass for custom/travel.
    - target_date: Target date as YYYY-MM-DD. Calculator sets this for standard goals.
    - current_cost: Current cost estimate for house/car/education/marriage goals.
    - years_until: Years until the goal event (used by calculator).
    - retirement_age: Desired retirement age (default 60, only for retirement goals).
    - link_asset_type: Asset type to link (fd, gold, epf_ppf, nps, esop, realestate, mf).
    - link_asset_id: Keyword to match a specific asset (e.g. "SBI" for FD,
      "Parag Parikh" for MF). If omitted, links the first matching asset.
    """
    # Authenticate via environment
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        _base_log.warning("Auth rejected: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    # Execute tool body with error handling
    try:
        return _goal_manage_impl(
            ctx, action, goal_id, goal_name, target_amount, target_date,
            current_cost, years_until, retirement_age, link_asset_type, link_asset_id,
        )
    except Exception as exc:
        _base_log.error(
            "Unhandled exception in goal_manage (user_id=%s): %s",
            ctx.user_id, str(exc),
        )
        return _make_error_response(
            "tool_error",
            "Internal error in goal_manage. The operation could not be completed.",
        )
