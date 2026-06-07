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

# Also log to a file for debugging (kiro-cli may not forward MCP server stderr)
_log_file = os.environ.get("ARTH_MCP_LOG_FILE")
if not _log_file:
    # Default: write to data/mcp_server.log relative to cwd (which is src/ on prod).
    # Falls back to /tmp if the data dir doesn't exist and can't be created.
    _data_dir = os.path.join(os.getcwd(), "data")
    try:
        os.makedirs(_data_dir, exist_ok=True)
        _log_file = os.path.join(_data_dir, "mcp_server.log")
    except OSError:
        _log_file = "/tmp/arth_mcp_server.log"

try:
    _file_handler = logging.FileHandler(_log_file, mode="a")
    _file_handler.setLevel(logging.DEBUG)
    _file_handler.setFormatter(logging.Formatter(
        "%(asctime)s [%(name)s] %(levelname)s: %(message)s"
    ))
    logging.getLogger().addHandler(_file_handler)
except OSError as _exc:
    print(f"WARNING: Could not open MCP log file {_log_file}: {_exc}", file=sys.stderr)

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

    # Initialize Phoenix tracing if enabled (PHOENIX_ENABLED=1).
    # This allows @mcp_tool spans to appear in the Phoenix trace tree.
    from finagent.tracing import init_tracing

    tracer = init_tracing()
    if tracer:
        log.info("Phoenix tracing initialized for MCP server.")

    # Import the server instance (triggers tool registration via imports in server.py)
    from finagent.mcp_server.server import mcp

    log.info("Starting Arth MCP server on streamable HTTP transport (http://127.0.0.1:8765/mcp)...")
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
