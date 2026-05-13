#!/bin/bash
# Quick deploy main branch to prod
set -e
cd /home/azureuser/finAgent
git pull origin main
cd src && .venv/bin/pip install -e ".[postgres]" --quiet
sudo systemctl restart arth
echo "Prod updated and restarted ✅"
