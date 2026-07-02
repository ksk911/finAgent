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

# Load .env so DATABASE_URL is available to alembic and agent installer
[ -f .env ] && export $(grep -v '^#' .env | xargs)

# Run any pending DB migrations
alembic upgrade head || echo "⚠️  alembic upgrade failed — check migration logs"

# Install/update agent configs
python ../scripts/install_arth_agent.py arth-test || echo "⚠️  arth-test agent config install failed (non-fatal)"
python ../scripts/install_arth_agent.py arth-tax || echo "⚠️  arth-tax agent config install failed (non-fatal)"

# arth-tax-v2: source files live in arth-tax repo, copy to finAgent agent dir for installer
if [ -d /home/azureuser/arth-tax/agent ]; then
    mkdir -p ../agent/arth-tax-v2
    cp -r /home/azureuser/arth-tax/agent/* ../agent/arth-tax-v2/
    python ../scripts/install_arth_agent.py arth-tax-v2 || echo "⚠️  arth-tax-v2 agent config install failed (non-fatal)"
fi

# Install/update MCP server systemd services
if [ -f ../scripts/arth-mcp.service ]; then
    sudo cp ../scripts/arth-mcp.service /etc/systemd/system/
fi
if [ -f ../scripts/arth-tax-mcp.service ]; then
    sudo cp ../scripts/arth-tax-mcp.service /etc/systemd/system/
fi
sudo systemctl daemon-reload
sudo systemctl enable arth-mcp 2>/dev/null || true
sudo systemctl restart arth-mcp
sudo systemctl enable arth-tax-mcp 2>/dev/null || true
sudo systemctl restart arth-tax-mcp

# Kill stale kiro + port 8001 before restart (ensures fresh agent configs)
sudo fuser -k 8001/tcp 2>/dev/null || true
sudo systemctl stop arth-beta 2>/dev/null || true
sleep 1
sudo systemctl start arth-beta
echo "Beta updated and restarted ✅"
