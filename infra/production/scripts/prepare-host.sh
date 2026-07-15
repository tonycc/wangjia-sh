#!/usr/bin/env bash
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
  echo "ERROR: prepare-host.sh must be run as root" >&2
  exit 1
fi
if [[ $# -ne 1 || ! -f "$1" ]]; then
  echo "Usage: $0 <deployment-ssh-public-key-file>" >&2
  exit 1
fi

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PRODUCTION_DIR=$(cd "$SCRIPT_DIR/.." && pwd)

command -v docker >/dev/null
command -v nginx >/dev/null
command -v systemctl >/dev/null
getent group docker >/dev/null

if ! id wangjia-deploy >/dev/null 2>&1; then
  useradd --create-home --shell /bin/bash wangjia-deploy
fi
usermod --password 'NP' wangjia-deploy
usermod --append --groups docker wangjia-deploy

install -d -o wangjia-deploy -g wangjia-deploy -m 0750 /opt/wangjia-sh
install -d -o wangjia-deploy -g wangjia-deploy -m 0750 /opt/wangjia-sh/incoming
install -d -o wangjia-deploy -g wangjia-deploy -m 0700 /var/lib/wangjia-backups
install -d -o wangjia-deploy -g wangjia-deploy -m 0700 /home/wangjia-deploy/.ssh
install -o wangjia-deploy -g wangjia-deploy -m 0600 "$1" \
  /home/wangjia-deploy/.ssh/authorized_keys

install -d -o www-data -g www-data -m 0750 /var/cache/nginx/storage
install -o root -g root -m 0644 "$PRODUCTION_DIR/nginx/default.conf" \
  /etc/nginx/conf.d/wangjia.conf
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl reload nginx

install -o root -g root -m 0644 "$PRODUCTION_DIR/systemd/wangjia-backup.service" \
  /etc/systemd/system/wangjia-backup.service
install -o root -g root -m 0644 "$PRODUCTION_DIR/systemd/wangjia-backup.timer" \
  /etc/systemd/system/wangjia-backup.timer
systemctl daemon-reload
systemctl enable --now wangjia-backup.timer

chown -R wangjia-deploy:wangjia-deploy /opt/wangjia-sh /var/lib/wangjia-backups
echo "Host preparation completed."
