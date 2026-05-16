"""Compatibility shim for tests that used the old finagent.actions goal functions.

After Milestone D, the actions package was deleted. These helpers provide the
same interface using the MCP tool handlers directly, so existing tests keep
working without rewriting every call site.
"""
import logging

from finagent.mcp_server.context import CallContext
from finagent.mcp_server.tools.goal_manage import _handle_create, _handle_update, _handle_link


def _make_ctx(user_id: int) -> CallContext:
    """Build a minimal CallContext for test use."""
    adapter = logging.LoggerAdapter(
        logging.getLogger("finagent.test"),
        extra={"user_id": user_id, "conversation_id": 0},
    )
    return CallContext(user_id=user_id, conversation_id=0, log=adapter)


async def create_goal(params: dict, user_id: int, context: dict) -> dict:
    """Compatibility wrapper for the old actions/create_goal.execute interface."""
    ctx = _make_ctx(user_id)
    result = _handle_create(ctx, params)
    # Map MCP response shape to old action response shape for test compat
    if result.get("error"):
        return {"error": result.get("message", "Unknown error")}
    return {
        "message": result.get("agent_summary", ""),
        "ui_data": result.get("ui_data", {}),
        "ui_component": result.get("ui_component"),
    }


async def update_goal(params: dict, user_id: int, context: dict) -> dict:
    """Compatibility wrapper for the old actions/update_goal.execute interface."""
    ctx = _make_ctx(user_id)
    result = _handle_update(ctx, params)
    if result.get("error"):
        return {"error": result.get("message", "Unknown error")}
    return {
        "message": result.get("agent_summary", ""),
        "ui_data": result.get("ui_data", {}),
        "ui_component": result.get("ui_component"),
    }


async def link_asset_to_goal(params: dict, user_id: int, context: dict) -> dict:
    """Compatibility wrapper for the old actions/link_asset_to_goal.execute interface."""
    ctx = _make_ctx(user_id)
    # Map old param names to new MCP tool param names
    mapped_params = {
        "goal_name": params.get("goal_name"),
        "link_asset_type": params.get("asset_type"),
        "link_asset_id": params.get("match", ""),
    }
    result = _handle_link(ctx, mapped_params)
    if result.get("error"):
        return {"error": result.get("message", "Unknown error")}
    return {
        "message": result.get("agent_summary", ""),
        "ui_data": result.get("ui_data", {}),
        "ui_component": result.get("ui_component"),
    }
