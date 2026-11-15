#!/usr/bin/env bash
# Copies the compose file, scripts and systemd units from an uploaded deploy
# folder into /opt/vanguard. Called by bootstrap-vm.sh and deploy.sh.
set -euo pipefail
SRC_DIR="$(cd "$(dirname "$0")/.." && pwd)"
source "$SRC_DIR/scripts/common.sh"

install -d -m 0755 "$APP_DIR" "$APP_DIR/bin"
install -m 0644 "$SRC_DIR/docker-compose.prod.yml" "$COMPOSE_FILE"
install -m 0755 "$SRC_DIR"/scripts/*.sh "$APP_DIR/bin/"
install -m 0644 "$SRC_DIR/systemd/vanguard-prune.service" /etc/systemd/system/
install -m 0644 "$SRC_DIR/systemd/vanguard-prune.timer" /etc/systemd/system/
