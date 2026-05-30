#!/bin/bash
# Arth production server setup (fresh VM)
# Usage: ./setup-prod.sh [email@example.com]
# Run as azureuser (not root) — script uses sudo only where needed.
set -e

DOMAIN="askarth.com"
EMAIL="${1:-admin@$DOMAIN}"
APP_DIR="/home/azureuser/finAgent/src"
APP_PORT=8000

echo "═══════════════════════════════════════════"
echo "  Arth Production Setup — $DOMAIN"
echo "═══════════════════════════════════════════"

# ─── Step 1: Python environment ───────────────────────────────────────────────
echo ""
echo "🐍 Step 1: Setting up Python environment..."

cd "$APP_DIR"
if [ ! -d .venv ]; then
    python3 -m venv .venv
    echo "   Created venv"
fi
source .venv/bin/activate
pip install -r requirements.lock
echo "✅ Python dependencies installed."

# ─── Step 1b: Install Arth agent config ───────────────────────────────────────
echo ""
echo "🤖 Step 1b: Installing Arth agent config..."
python ../scripts/install_arth_agent.py arth || echo "⚠️  Agent config install failed (non-fatal)"

# ─── Step 2: Systemd service ──────────────────────────────────────────────────
echo ""
echo "⚙️  Step 2: Creating systemd service..."

# Build PATH: include ~/.local/bin (kiro-cli) + NVM bin (node/gemini)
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
WorkingDirectory=$APP_DIR
EnvironmentFile=$APP_DIR/.env
ExecStart=$APP_DIR/.venv/bin/uvicorn finagent.main:app --host 127.0.0.1 --port $APP_PORT
Restart=always
RestartSec=3
Environment=PATH=$SVC_PATH

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable arth
echo "✅ Systemd service created."

# ─── Step 3: Verify app starts ────────────────────────────────────────────────
echo ""
echo "🧪 Step 3: Verifying app starts on localhost:$APP_PORT..."

if [ ! -f "$APP_DIR/.env" ]; then
    echo "❌ Missing $APP_DIR/.env — create it first with DATABASE_URL, etc."
    echo "   See $APP_DIR/.env.example for reference."
    exit 1
fi

sudo systemctl start arth
sleep 3

if curl -sf http://127.0.0.1:$APP_PORT/health > /dev/null 2>&1; then
    echo "✅ App is running on localhost:$APP_PORT"
elif curl -sf http://127.0.0.1:$APP_PORT/ > /dev/null 2>&1; then
    echo "✅ App is running on localhost:$APP_PORT"
else
    echo "⚠️  App may not be healthy yet. Check: journalctl -u arth -n 20"
    echo "   Continuing with nginx setup anyway..."
fi

# ─── Step 4: Nginx reverse proxy ─────────────────────────────────────────────
echo ""
echo "🌐 Step 4: Setting up nginx reverse proxy..."

sudo apt update -qq && sudo apt install -y -qq nginx certbot python3-certbot-nginx

sudo tee /etc/nginx/sites-available/arth > /dev/null <<EOF
server {
    listen 80;
    server_name $DOMAIN www.$DOMAIN;

    location / {
        proxy_pass http://127.0.0.1:$APP_PORT;
        proxy_read_timeout 300;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
    }
}
EOF

sudo ln -sf /etc/nginx/sites-available/arth /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl restart nginx
echo "✅ Nginx configured. http://$DOMAIN → localhost:$APP_PORT"

# ─── Step 5: SSL ─────────────────────────────────────────────────────────────
echo ""
read -p "🔒 Step 5: Set up HTTPS with Let's Encrypt? [Y/n] " ssl
if [[ "${ssl:-Y}" =~ ^[Yy]$ ]]; then
    sudo certbot --nginx -d "$DOMAIN" -d "www.$DOMAIN" --non-interactive --agree-tos -m "$EMAIL"
    echo "✅ HTTPS enabled."
else
    echo "⏭️  Skipped. Run later: sudo certbot --nginx -d $DOMAIN -d www.$DOMAIN"
fi

# ─── Done ─────────────────────────────────────────────────────────────────────
echo ""
echo "═══════════════════════════════════════════"
echo "  🎉 Production setup complete!"
echo "  https://$DOMAIN is live."
echo "═══════════════════════════════════════════"
echo ""
echo "Useful commands:"
echo "  journalctl -u arth -f          # tail logs"
echo "  sudo systemctl restart arth    # restart app"
echo "  ./scripts/update-prod.sh       # deploy latest main"
