#!/usr/bin/env bash
# Shared helpers for the server scripts (AWS Lightsail, Ubuntu 24.04).
# Server settings live in /opt/vanguard/server.conf (written by bootstrap-server.sh).
set -euo pipefail

APP_DIR=/opt/vanguard
COMPOSE_FILE="$APP_DIR/docker-compose.yml"
COMPOSE_ENV="$APP_DIR/compose.env"
SERVER_CONF="$APP_DIR/server.conf"

log() { echo "[$(TZ=Asia/Kuala_Lumpur date '+%Y-%m-%d %H:%M:%S %Z')] $*"; }

load_conf() {
  [[ -f "$SERVER_CONF" ]] || { log "missing $SERVER_CONF (run bootstrap-server.sh)"; exit 1; }
  # shellcheck disable=SC1090
  source "$SERVER_CONF"
  : "${API_HOST:?API_HOST missing in $SERVER_CONF}"
}

compose() {
  docker compose -f "$COMPOSE_FILE" --env-file "$COMPOSE_ENV" "$@"
}

disk_usage() {
  df -h / | awk 'NR==2 {print $3 " used of " $2 " (" $5 ")"}'
}
