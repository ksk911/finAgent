#!/bin/bash
# Quick deploy main branch to prod
set -e
cd /home/azureuser/finAgent
git pull origin main

cd src
# Recreate venv if missing
if [ ! -f .venv/bin/pip ]; then
    echo "⚠️  venv missing — recreating..."
    python3 -m venv .venv
fi
.venv/bin/pip install -e ".[postgres]" --quiet
.venv/bin/python ../scripts/migrate_add_access_status.py

sudo systemctl restart arth
echo "Prod updated and restarted ✅"
