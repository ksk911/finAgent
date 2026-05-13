#!/bin/bash
# Arth production server setup (fresh VM)
# Usage: sudo ./setup-prod.sh [email@example.com]
# Assumes: Ubuntu/Debian, azureuser home, repo cloned at /home/azureuser/finAgent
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
echo "� Step 1: Setting up Python environment..."

if [ ! -f "$APP_DIR/.venv/bin/pip" ]; then
    sudo -u azureuser python3 -m venv "$APP_DIR/.venv"
    echo "   Created venv at $APP_DIR/.venv"
fi
sudo -u azureuser "$APP_DIR/.venv/bin/pip" install -e "$APP_DIR/.[postgres]" --quiet
echo "✅ Python dependencies installed."

# ─── Step 2: Systemd service ──────────────────────────────────────────────────
echo ""
echo "⚙️  Step 2: Creating systemd service..."

cat > /etc/systemd/system/arth.service <<EOF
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

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable arth
echo "✅ Systemd service created."

# ─── Step 3: Verify app starts ────────────────────────────────────────────────
echo ""
echo "🧪 Step 3: Verifying app starts on localhost:$APP_PORT..."

if [ ! -f "$APP_DIR/.env" ]; then
    echo "❌ Missing $APP_DIR/.env — create it first with DATABASE_URL, etc."
    echo "   See $APP_DIR/.env.example for reference."
    exit 1
fi

systemctl start arth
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

if command -v apt &>/dev/null; then
    apt update -qq && apt install -y -qq nginx certbot python3-certbot-nginx
elif command -v yum &>/dev/null; then
    yum install -y nginx certbot python3-certbot-nginx
else
    echo "❌ Unsupported package manager"; exit 1
fi

cat > /etc/nginx/sites-available/arth <<EOF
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

ln -sf /etc/nginx/sites-available/arth /etc/nginx/sites-enabled/
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl restart nginx
echo "✅ Nginx configured. http://$DOMAIN → localhost:$APP_PORT"

# ─── Step 5: SSL ─────────────────────────────────────────────────────────────
echo ""
read -p "🔒 Step 5: Set up HTTPS with Let's Encrypt? [Y/n] " ssl
if [[ "${ssl:-Y}" =~ ^[Yy]$ ]]; then
    certbot --nginx -d "$DOMAIN" -d "www.$DOMAIN" --non-interactive --agree-tos -m "$EMAIL"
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
echo "🎉 Done! Your app is live at http://$DOMAIN"
echo ""
echo "📋 Next: Create the systemd service for the app:"
echo "   sudo tee /etc/systemd/system/arth.service <<EOF"
echo "   [Unit]"
echo "   Description=Arth (prod)"
echo "   After=network.target"
echo ""
echo "   [Service]"
echo "   User=azureuser"
echo "   WorkingDirectory=/home/azureuser/finAgent/src"
echo "   EnvironmentFile=/home/azureuser/finAgent/src/.env"
echo "   ExecStart=/home/azureuser/finAgent/src/.venv/bin/uvicorn finagent.main:app --host 127.0.0.1 --port 8000"
echo "   Restart=always"
echo ""
echo "   [Install]"
echo "   WantedBy=multi-user.target"
echo "   EOF"
echo ""
echo "   Then add DATABASE_URL to /home/azureuser/finAgent/src/.env:"
echo "   DATABASE_URL=postgresql://postgres:PASSWORD@db.XXXX.supabase.co:5432/postgres"
echo ""
echo "   sudo systemctl daemon-reload && sudo systemctl enable --now arth"
