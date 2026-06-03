#!/bin/bash
# Quick deploy main branch to prod
set -e
cd /home/azureuser/finAgent
git pull origin main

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
pip install -r requirements.lock --quiet

# Install/update agent config (prod runs arth)
python ../scripts/install_arth_agent.py arth || echo "⚠️  Agent config install failed (non-fatal)"

sudo systemctl restart arth
echo "Prod updated and restarted ✅"
