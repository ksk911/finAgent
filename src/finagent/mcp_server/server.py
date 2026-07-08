"""FastMCP server instance and tool registration.

The single FastMCP instance lives here. Tools are registered by importing
their modules (each module calls `mcp.tool` on import). For now the server
starts with zero tools — they are added in later milestones.
"""

from mcp.server.fastmcp import FastMCP

mcp = FastMCP(
    name="arth-tools",
    host="127.0.0.1",
    port=8765,
    instructions=(
        "Arth MCP server — Indian financial advisor domain tools.\n\n"
        "AUTHENTICATION: Every tool requires a `user_id` parameter (integer). "
        "You MUST pass the user_id value from the <profile> context to every "
        "tool call. The user_id is always present in the profile JSON at the "
        "top level. If you do not pass user_id, the tool will return an auth error."
    ),
)

# Tool modules will be imported here as they are implemented:
from finagent.mcp_server.tools import goal_manage  # noqa: F401
from finagent.mcp_server.tools import profile_collect  # noqa: F401
from finagent.mcp_server.tools import mf_analyze  # noqa: F401
from finagent.mcp_server.tools import mf_search  # noqa: F401
from finagent.mcp_server.tools import portfolio_view  # noqa: F401
from finagent.mcp_server.tools import nps_lookup  # noqa: F401
from finagent.mcp_server.tools import mf_overlap  # noqa: F401
from finagent.mcp_server.tools import tax_tools  # noqa: F401
from finagent.mcp_server.tools import parse_docs  # noqa: F401
from finagent.mcp_server.tools import knowledge_search  # noqa: F401
from finagent.mcp_server.tools import think  # noqa: F401
