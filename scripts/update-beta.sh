#!/bin/bash
# Quick deploy dev branch to beta
set -e
cd /home/azureuser/finAgent-beta
git pull origin dev

# Load secrets from .env (gitignored, created once on VM).
# If GITHUB_PAT is set from CI but missing in .env, persist it.
if [ -n "$GITHUB_PAT" ] && [ ! -f .env ]; then
    echo "GITHUB_PAT=$GITHUB_PAT" > .env
fi
if [ -f .env ]; then
    export $(grep -v '^#' .env | xargs)
fi

cd src
if [ ! -d .venv ]; then
    echo "⚠️  venv missing — recreating..."
    python3 -m venv .venv
fi
source .venv/bin/activate
pip install -e . --quiet

# Load .env so DATABASE_URL is available to the agent installer
[ -f .env ] && export $(grep -v '^#' .env | xargs)

# Install/update agent config (beta runs arth-test)
python ../scripts/install_arth_agent.py arth-test || echo "⚠️  Agent config install failed (non-fatal)"

# Install/update MCP server systemd service
if [ -f ../scripts/arth-mcp.service ]; then
    sudo cp ../scripts/arth-mcp.service /etc/systemd/system/
    sudo systemctl daemon-reload
    sudo systemctl enable arth-mcp 2>/dev/null || true
    sudo systemctl restart arth-mcp
fi

# Kill any stale process holding port 8001 (prevents restart failures)
sudo fuser -k 8001/tcp 2>/dev/null || true
sudo systemctl restart arth-beta
echo "Beta updated and restarted ✅"
