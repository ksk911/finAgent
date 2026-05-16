"""FastMCP server instance and tool registration.

The single FastMCP instance lives here. Tools are registered by importing
their modules (each module calls `mcp.tool` on import). For now the server
starts with zero tools — they are added in later milestones.
"""

from mcp.server.fastmcp import FastMCP

mcp = FastMCP(
    name="arth-tools",
    instructions=(
        "Arth MCP server — Indian financial advisor domain tools.\n\n"
        "AUTHENTICATION: Tools accept an optional `user_id` parameter. "
        "Pass the user_id from the <profile> context (the integer value). "
        "If omitted, the server resolves it from the environment automatically."
    ),
)

# Tool modules will be imported here as they are implemented:
from finagent.mcp_server.tools import goal_manage  # noqa: F401
from finagent.mcp_server.tools import profile_collect  # noqa: F401
from finagent.mcp_server.tools import mf_analyze  # noqa: F401
from finagent.mcp_server.tools import insurance_search  # noqa: F401
