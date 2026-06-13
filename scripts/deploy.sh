#!/bin/bash
set -e

# ─────────────────────────────────────────────────────────
# 王家AI装修 — 腾讯云轻量服务器一键部署脚本
# 用法: bash scripts/deploy.sh [域名]
# ─────────────────────────────────────────────────────────

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

log()  { echo -e "${GREEN}[INFO]${NC} $*"; }
warn() { echo -e "${YELLOW}[WARN]${NC} $*"; }
err()  { echo -e "${RED}[ERROR]${NC} $*"; }

DOMAIN="${1:-}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
ENV_FILE="$PROJECT_DIR/infra/docker/.env.production"
NGINX_CONF_SRC="$PROJECT_DIR/infra/nginx/default.conf"
ADMIN_WEB_DIR="$PROJECT_DIR/apps/admin-web"
ADMIN_DIST_DIR="/opt/wangjia-sh/admin-web/dist"

# ── Prerequisites ────────────────────────────────────────
log "Checking prerequisites..."

if ! command -v docker &> /dev/null; then
  err "Docker is not installed. Install it first:"
  echo "  curl -fsSL https://get.docker.com | sh"
  exit 1
fi

if ! docker compose version &> /dev/null 2>&1; then
  err "Docker Compose plugin is not available."
  exit 1
fi

if ! command -v node &> /dev/null; then
  warn "Node.js not found — admin-web will be skipped (API only deployment)."
  SKIP_ADMIN=true
else
  SKIP_ADMIN=false
fi

# ── Domain configuration ──────────────────────────────────
if [ -z "$DOMAIN" ]; then
  if [ -f "$ENV_FILE" ]; then
    DOMAIN=$(grep -oP 'https://\K[^/]+' "$ENV_FILE" 2>/dev/null | head -1 || true)
  fi
  if [ -z "$DOMAIN" ]; then
    warn "No domain provided. Using server IP for health checks."
    DOMAIN="localhost"
  fi
fi

log "Deploying to domain: $DOMAIN"

# ── Generate .env.production ──────────────────────────────
if [ ! -f "$ENV_FILE" ]; then
  log "Generating $ENV_FILE ..."

  PG_PASS=$(openssl rand -hex 16)
  MINIO_PASS=$(openssl rand -hex 16)
  JWT_SECRET=$(openssl rand -hex 32)
  PHONE_SECRET=$(openssl rand -hex 32)
  ADMIN_PASS=$(openssl rand -hex 8)

  cat > "$ENV_FILE" <<ENVEOF
# ── PostgreSQL ───────────────────────────────────────────
POSTGRES_USER=ai_interior
POSTGRES_PASSWORD=${PG_PASS}
POSTGRES_DB=ai_interior

# ── MinIO ─────────────────────────────────────────────────
MINIO_ROOT_USER=minioadmin
MINIO_ROOT_PASSWORD=${MINIO_PASS}

# ── Object Storage ───────────────────────────────────────
OBJECT_STORAGE_BUCKET=ai-interior-prod
OBJECT_STORAGE_PUBLIC_BASE_URL=https://${DOMAIN}/assets
OBJECT_STORAGE_REGION=us-east-1

# ── Security ──────────────────────────────────────────────
JWT_SECRET_KEY=${JWT_SECRET}
PHONE_HASH_SECRET=${PHONE_SECRET}
ADMIN_LOCAL_PASSWORD=${ADMIN_PASS}

# ── CORS ──────────────────────────────────────────────────
CORS_ALLOWED_ORIGINS=https://${DOMAIN}

# ── WeChat ────────────────────────────────────────────────
WECHAT_APP_ID=
WECHAT_APP_SECRET=
WECHAT_SUBSCRIBE_MESSAGE_ENABLED=false

# ── AI Rendering ─────────────────────────────────────────
OPENAI_API_KEY=
OPENAI_BASE_URL=https://api.openai.com/v1

# ── Kujiale ───────────────────────────────────────────────
KUJIALE_MODE=real
ENVEOF

  log "Generated $ENV_FILE with random secrets."
  echo ""
  warn "IMPORTANT: Edit $ENV_FILE and fill in these values before continuing:"
  echo "  - WECHAT_APP_ID / WECHAT_APP_SECRET  (WeChat miniapp credentials)"
  echo "  - OPENAI_API_KEY                     (OpenAI API key)"
  echo "  - CORS_ALLOWED_ORIGINS               (verify domain is correct)"
  echo ""
  echo "  Admin initial password:  ${ADMIN_PASS}"
  echo ""
  read -rp "Press Enter after editing the file, or Ctrl-C to abort... "
fi

# ── Build & Start Docker ──────────────────────────────────
log "Building Docker images and starting services..."
cd "$PROJECT_DIR/infra/docker"

docker compose -f docker-compose.prod.yml --env-file .env.production build --pull
docker compose -f docker-compose.prod.yml --env-file .env.production up -d

log "Waiting for services to be healthy..."
sleep 5

# ── Initialize MinIO bucket ───────────────────────────────
log "Initializing MinIO bucket..."
bash "$PROJECT_DIR/scripts/init-minio.sh" "${OBJECT_STORAGE_BUCKET:-ai-interior-prod}" 2>/dev/null || {
  warn "MinIO init skipped (mc client may not be available)."
  warn "Run 'scripts/init-minio.sh' manually after installing mc."
}

# ── Nginx setup ───────────────────────────────────────────
if command -v nginx &> /dev/null; then
  log "Configuring Nginx..."
  sudo cp "$NGINX_CONF_SRC" /etc/nginx/sites-available/wangjia-sh
  sudo sed -i "s/server_name _;/server_name ${DOMAIN};/g" /etc/nginx/sites-available/wangjia-sh
  sudo ln -sf /etc/nginx/sites-available/wangjia-sh /etc/nginx/sites-enabled/
  sudo nginx -t && sudo systemctl reload nginx
  log "Nginx configured."
else
  warn "Nginx not installed. Install and configure manually:"
  echo "  apt install -y nginx"
  echo "  cp $NGINX_CONF_SRC /etc/nginx/sites-available/wangjia-sh"
fi

# ── SSL via certbot ────────────────────────────────────────
if command -v certbot &> /dev/null; then
  log "Obtaining SSL certificate..."
  sudo certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos --email "admin@${DOMAIN}" || true
else
  warn "certbot not installed. For HTTPS, run:"
  echo "  apt install -y certbot python3-certbot-nginx"
  echo "  certbot --nginx -d $DOMAIN"
fi

# ── Build admin-web ────────────────────────────────────────
if [ "$SKIP_ADMIN" = false ]; then
  log "Building admin-web..."
  cd "$ADMIN_WEB_DIR"
  npm ci --production=false
  npm run build

  log "Deploying admin-web to $ADMIN_DIST_DIR ..."
  sudo mkdir -p "$ADMIN_DIST_DIR"
  sudo rm -rf "$ADMIN_DIST_DIR"/*
  sudo cp -r dist/* "$ADMIN_DIST_DIR/"
  sudo chown -R www-data:www-data /opt/wangjia-sh
  log "admin-web deployed."
fi

# ── Done ───────────────────────────────────────────────────
echo ""
log "============================================="
log " Deployment complete!"
log "============================================="
echo ""
echo "  Health check:  curl https://${DOMAIN}/healthz"
echo "  Admin panel:   https://${DOMAIN}/admin"
echo "  API base:      https://${DOMAIN}/api"
echo ""
if [ -f "$ENV_FILE" ]; then
  echo "  Admin password: $(grep ADMIN_LOCAL_PASSWORD "$ENV_FILE" | cut -d= -f2)"
fi
echo ""
log "Run 'docker compose -f infra/docker/docker-compose.prod.yml ps' to check service status."
