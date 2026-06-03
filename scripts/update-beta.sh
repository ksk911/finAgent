#!/bin/bash
# Quick deploy dev branch to beta
set -e
cd /home/azureuser/finAgent-beta
git pull origin dev

# Load secrets from .env (gitignored, created once on VM)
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

# Install/update agent config (beta runs arth-test)
python ../scripts/install_arth_agent.py arth-test || echo "⚠️  Agent config install failed (non-fatal)"

# Kill any stale process holding port 8001 (prevents restart failures)
sudo fuser -k 8001/tcp 2>/dev/null || true
sudo systemctl restart arth-beta
echo "Beta updated and restarted ✅"
