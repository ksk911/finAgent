#!/bin/bash
set -e
cd "$(dirname "$0")/src"

# Load env vars first (so PHOENIX_ENABLED etc. are available)
[ -f .env ] && export $(grep -v '^#' .env | xargs)

echo "🔍 Checking Python..."
python3.11 --version 2>/dev/null | grep -qE "3\.(1[1-9]|[2-9][0-9])" || {
    echo "❌ Python 3.11+ required. Found: $(python3.11 --version 2>&1)"
    exit 1
}
echo "✅ $(python3.11 --version)"

# Create venv if needed
if [ ! -d .venv ]; then
    echo "📦 Creating virtual environment..."
    python3.11 -m venv .venv
fi
source .venv/bin/activate

# Install deps
echo "📦 Installing dependencies..."
pip install -e . --quiet 2>&1 || { echo "❌ Dependency install failed"; exit 1; }

# Install postgres driver if DATABASE_URL points to postgres
if echo "${DATABASE_URL:-}" | grep -qi "^postgres"; then
    echo "🐘 PostgreSQL detected — installing postgres driver..."
    pip install -e ".[postgres]" --quiet 2>&1
fi

# Install tracing deps + start Phoenix if enabled
if [ "${PHOENIX_ENABLED:-0}" = "1" ] || [ "${PHOENIX_ENABLED:-}" = "true" ]; then
    echo "📡 Phoenix tracing enabled — installing tracing deps..."
    pip install -e ".[tracing]" --quiet 2>&1

    # Start Phoenix via container if not already running
    if ! curl -s http://localhost:6006 >/dev/null 2>&1; then
        CONTAINER_CMD=""
        if command -v podman &>/dev/null; then
            CONTAINER_CMD="podman"
        elif command -v docker &>/dev/null; then
            CONTAINER_CMD="docker"
        fi

        if [ -n "$CONTAINER_CMD" ]; then
            echo "🔭 Starting Phoenix via $CONTAINER_CMD on http://localhost:6006..."
            $CONTAINER_CMD rm -f phoenix 2>/dev/null || true
            $CONTAINER_CMD run -d --name phoenix -p 6006:6006 arizephoenix/phoenix:latest >/dev/null 2>&1
            sleep 2
            echo "✅ Phoenix running ($CONTAINER_CMD) — UI at http://localhost:6006"
        else
            echo "❌ podman or docker required for Phoenix. Install one and retry."
            echo "   Tracing will send data but no UI available."
        fi
    else
        echo "✅ Phoenix already running on port 6006"
    fi
fi

# Install agent configs (uses ARTH_AGENT_NAME from .env, defaults to arth)
AGENT_NAME="${ARTH_AGENT_NAME:-arth}"
echo "🤖 Installing Arth agent config ($AGENT_NAME)..."
python ../scripts/install_arth_agent.py "$AGENT_NAME" || echo "⚠️  Agent config install failed (non-fatal)"

echo "🤖 Installing Arth tax agent config (arth-tax)..."
python ../scripts/install_arth_agent.py arth-tax || echo "⚠️  Tax agent config install failed (non-fatal)"

# Check LLM CLI
echo ""
echo "🤖 Checking LLM providers..."
if command -v kiro-cli &>/dev/null; then
    echo "✅ kiro-cli found"
elif command -v claude &>/dev/null; then
    echo "✅ claude CLI found"
elif command -v gemini &>/dev/null; then
    echo "✅ gemini CLI found"
else
    echo "⚠️  No LLM CLI found. Install kiro-cli, claude, or gemini CLI."
    echo "   Or configure an API key in config.toml"
fi

# Default config
if [ ! -f config.toml ]; then
    echo "📝 Creating default config..."
    cp config.toml.example config.toml
fi

# Launch MCP servers in background (HTTP, shared by all kiro-cli processes)
echo ""
echo "🔧 Starting MCP server on http://localhost:8765/mcp..."
ARTH_DB_PATH="$(pwd)/data/finagent.db" PHOENIX_ENABLED="${PHOENIX_ENABLED:-0}" \
  python -m finagent.mcp_server &
MCP_PID=$!
sleep 2
echo "✅ MCP server running (pid=$MCP_PID)"

echo "🔧 Starting Tax MCP server on http://localhost:8766/mcp..."
ARTH_DB_PATH="$(pwd)/data/finagent.db" MCP_PORT=8766 \
  python -m finagent.mcp_server.tax_server &
TAX_MCP_PID=$!
trap "kill $MCP_PID $TAX_MCP_PID 2>/dev/null" EXIT
sleep 2
echo "✅ Tax MCP server running (pid=$TAX_MCP_PID)"

# Launch
echo ""
echo "🚀 Starting FinAgent on http://0.0.0.0:8000"
python -m finagent.main
