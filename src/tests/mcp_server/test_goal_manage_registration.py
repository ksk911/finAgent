"""Verify goal_manage is properly registered on the MCP server."""
import os
import pytest

os.environ.setdefault("ARTH_MCP_SECRET", "test-secret-at-least-16-bytes!!")


def test_tool_registered():
    """goal_manage appears in the MCP server's tool list."""
    from finagent.mcp_server.server import mcp
    tools = mcp._tool_manager._tools
    assert "goal_manage" in tools


def test_tool_has_description():
    """goal_manage has a multi-sentence description."""
    from finagent.mcp_server.server import mcp
    tool = mcp._tool_manager._tools["goal_manage"]
    assert tool.description
    # Should be 3-4 sentences per the task requirement
    assert len(tool.description) > 100


def test_tool_parameters_include_required_fields():
    """goal_manage exposes the expected parameters in its JSON schema."""
    from finagent.mcp_server.server import mcp
    tool = mcp._tool_manager._tools["goal_manage"]
    props = tool.parameters.get("properties", {})
    expected = {
        "envelope", "user_id", "action", "goal_id", "goal_name",
        "target_amount", "target_date", "current_cost", "years_until",
        "retirement_age", "link_asset_type", "link_asset_id",
    }
    assert expected == set(props.keys())


def test_action_is_required():
    """The 'action' parameter should be required."""
    from finagent.mcp_server.server import mcp
    tool = mcp._tool_manager._tools["goal_manage"]
    required = tool.parameters.get("required", [])
    assert "action" in required
    assert "envelope" in required
    assert "user_id" in required
