#!/bin/bash
# Quick deploy main branch to prod
cd /home/azureuser/finAgent
git pull origin main
cd src && .venv/bin/pip install -e . --quiet
.venv/bin/python ../scripts/migrate_add_access_status.py
sudo systemctl restart arth
echo "Prod updated and restarted ✅"
