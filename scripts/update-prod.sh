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
pip install -r requirements.lock --no-deps
pip install -e . --no-deps

# Load .env so DATABASE_URL is available to the agent installer
[ -f .env ] && export $(grep -v '^#' .env | xargs)

# Install/update agent config (prod runs arth)
python ../scripts/install_arth_agent.py arth || echo "⚠️  Agent config install failed (non-fatal)"

# Ensure systemd service has correct PATH (kiro-cli lives in ~/.local/bin)
SVC_PATH="/home/azureuser/.local/bin"
NVM_BIN=$(dirname "$(which node 2>/dev/null)")
if [ -n "$NVM_BIN" ] && [ "$NVM_BIN" != "/home/azureuser/.local/bin" ]; then
  SVC_PATH="$SVC_PATH:$NVM_BIN"
fi
SVC_PATH="$SVC_PATH:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

sudo tee /etc/systemd/system/arth.service > /dev/null <<EOF
[Unit]
Description=Arth (production)
After=network.target

[Service]
User=azureuser
WorkingDirectory=/home/azureuser/finAgent/src
EnvironmentFile=/home/azureuser/finAgent/src/.env
ExecStart=/home/azureuser/finAgent/src/.venv/bin/uvicorn finagent.main:app --host 127.0.0.1 --port 8000
Restart=always
RestartSec=3
Environment=PATH=$SVC_PATH

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl restart arth
echo "Prod updated and restarted ✅"
