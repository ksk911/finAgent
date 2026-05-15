"""Entry point: python -m finagent.mcp_server

Boots the Arth MCP server on stdio transport and runs forever.
kiro-cli spawns this process and communicates via JSON-RPC over stdin/stdout.
"""

import logging
import os
import sys

# Configure logging to stderr so it doesn't interfere with stdio MCP transport.
logging.basicConfig(
    level=os.environ.get("ARTH_MCP_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    stream=sys.stderr,
)

log = logging.getLogger("finagent.mcp_server")


def main() -> None:
    """Initialize the database and run the MCP server on stdio."""
    # Initialize the storage layer so tools can access the DB.
    # ARTH_DB_PATH is translated to DATABASE_URL for the storage module.
    db_path = os.environ.get("ARTH_DB_PATH")
    if db_path:
        os.environ.setdefault("DATABASE_URL", f"sqlite:///{db_path}")

    from finagent.storage import init_db

    init_db()
    log.info("Storage layer initialized.")

    # Import the server instance (triggers tool registration via imports in server.py)
    from finagent.mcp_server.server import mcp

    log.info("Starting Arth MCP server on stdio transport...")
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
