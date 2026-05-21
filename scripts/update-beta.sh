#!/bin/bash
# Quick deploy dev branch to beta
set -e
cd /home/azureuser/finAgent-beta
git pull origin dev

cd src
if [ ! -d .venv ]; then
    echo "⚠️  venv missing — recreating..."
    python3 -m venv .venv
fi
source .venv/bin/activate
pip install -e . --quiet

# Install/update agent config
python ../scripts/install_arth_agent.py || echo "⚠️  Agent config install failed (non-fatal)"

# Ensure DEV_MODE and PATH are set in beta service
SVCFILE=/etc/systemd/system/arth-beta.service
NEED_RELOAD=0
if ! grep -q 'DEV_MODE' "$SVCFILE" 2>/dev/null; then
  sudo sed -i '/\[Service\]/a Environment=DEV_MODE=1' "$SVCFILE"
  NEED_RELOAD=1
fi
# Add node/gemini to PATH so systemd can find gemini CLI
NVM_BIN=$(dirname "$(which gemini 2>/dev/null || which node 2>/dev/null)")
if [ -n "$NVM_BIN" ] && ! grep -q "$NVM_BIN" "$SVCFILE" 2>/dev/null; then
  sudo sed -i "s|^Environment=PATH=.*||" "$SVCFILE"  # remove old PATH line if any
  sudo sed -i "/\[Service\]/a Environment=PATH=$NVM_BIN:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" "$SVCFILE"
  NEED_RELOAD=1
fi
[ "$NEED_RELOAD" = "1" ] && sudo systemctl daemon-reload
# Kill any stale process holding port 8001 (prevents restart failures)
sudo fuser -k 8001/tcp 2>/dev/null || true
sudo systemctl restart arth-beta
echo "Beta updated and restarted ✅"
