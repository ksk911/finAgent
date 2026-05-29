#!/bin/bash
# Run this on the Azure VM (20.98.218.146) as azureuser
# Sets up beta.askarth.com alongside prod askarth.com
set -e

echo "=== 1. Clone beta instance ==="
cd /home/azureuser
if [ -d finAgent-beta ]; then
  echo "finAgent-beta already exists, pulling latest..."
  cd finAgent-beta && git pull origin dev && cd ..
else
  git clone -b dev https://github.com/Suraj1074/finAgent.git finAgent-beta
fi

echo "=== 2. Set up beta venv ==="
cd finAgent-beta/src
python3.11 -m venv .venv
.venv/bin/pip install -e ".[postgres,dev]" --quiet

echo "=== 2b. Install Arth agent config ==="
cd /home/azureuser/finAgent-beta/src
.venv/bin/python ../scripts/install_arth_agent.py arth-test || echo "⚠️  Agent config install failed (non-fatal)"

echo "=== 3. Create beta .env file ==="
if [ ! -f /home/azureuser/finAgent-beta/src/.env ]; then
  cat > /home/azureuser/finAgent-beta/src/.env <<'ENVEOF'
# Beta environment
DEV_MODE=1
ENVEOF
  echo "⚠️  Edit /home/azureuser/finAgent-beta/src/.env with your Supabase credentials"
else
  echo ".env already exists, skipping"
fi

echo "=== 4. Create beta data directory ==="
mkdir -p /home/azureuser/finAgent-beta/data

echo "=== 5. Create beta systemd service ==="
# Build PATH: include ~/.local/bin (kiro-cli) + NVM bin (node/gemini)
SVC_PATH="/home/azureuser/.local/bin"
NVM_BIN=$(dirname "$(which node 2>/dev/null)")
if [ -n "$NVM_BIN" ] && [ "$NVM_BIN" != "/home/azureuser/.local/bin" ]; then
  SVC_PATH="$SVC_PATH:$NVM_BIN"
fi
SVC_PATH="$SVC_PATH:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

sudo tee /etc/systemd/system/arth-beta.service > /dev/null <<EOF
[Unit]
Description=Arth Beta (dev branch)
After=network.target

[Service]
User=azureuser
WorkingDirectory=/home/azureuser/finAgent-beta/src
EnvironmentFile=/home/azureuser/finAgent-beta/src/.env
ExecStart=/home/azureuser/finAgent-beta/src/.venv/bin/uvicorn finagent.main:app --host 127.0.0.1 --port 8001
Restart=always
Environment=DEV_MODE=1
Environment=PATH=$SVC_PATH

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable arth-beta
sudo systemctl start arth-beta

echo "=== 6. Create nginx config for beta ==="
sudo tee /etc/nginx/sites-available/beta.askarth.com > /dev/null <<'EOF'
server {
    listen 80;
    server_name beta.askarth.com;

    location / {
        proxy_pass http://127.0.0.1:8001;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
EOF

sudo ln -sf /etc/nginx/sites-available/beta.askarth.com /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx

echo "=== 7. SSL certificate ==="
sudo certbot --nginx -d beta.askarth.com --non-interactive --agree-tos --redirect

echo "=== Done! ==="
echo "Beta running at https://beta.askarth.com (port 8001, dev branch)"
echo "Prod unchanged at https://askarth.com (port 8000, main branch)"
