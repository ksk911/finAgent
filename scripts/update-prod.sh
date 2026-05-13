#!/bin/bash
# Quick deploy main branch to prod
set -e
cd /home/azureuser/finAgent
git pull origin main

cd src
if [ ! -d .venv ]; then
    echo "⚠️  venv missing — recreating..."
    python3 -m venv .venv
fi
source .venv/bin/activate
pip install -r requirements.lock --quiet

sudo systemctl restart arth
echo "Prod updated and restarted ✅"
