#!/usr/bin/env bash
# Start (or roll back to) an image tag that is already loaded on the server:
#   CI:        ci-deploy.sh loads the images, then runs this from the upload
#   rollback:  sudo /opt/vanguard/bin/deploy.sh <older-tag>   (see deploy-history)
set -euo pipefail
TAG="${1:?usage: deploy.sh <image-tag>}"
SRC_DIR="$(cd "$(dirname "$0")/.." && pwd)"
source "$SRC_DIR/scripts/common.sh"

# Fresh compose file / scripts when run from an uploaded folder.
if [[ "$SRC_DIR" != "$APP_DIR" ]]; then
  bash "$SRC_DIR/scripts/install-files.sh"
  systemctl daemon-reload
fi
cd "$APP_DIR"
load_conf

[[ -f .env.production ]] || { log "missing $APP_DIR/.env.production"; exit 1; }
chmod 600 .env.production
for image in "vanguard-backend:$TAG" "vanguard-caddy:$TAG"; do
  docker image inspect "$image" >/dev/null 2>&1 || { log "image $image is not on this server"; exit 1; }
done

PREV_TAG="$(sed -n 's/^BACKEND_TAG=//p' "$COMPOSE_ENV" 2>/dev/null || true)"

write_env() {
  printf 'BACKEND_TAG=%s\nCADDY_TAG=%s\nAPI_HOST=%s\n' "$1" "$1" "$API_HOST" > "$COMPOSE_ENV"
}

wait_healthy() {
  local id status
  for _ in $(seq 1 40); do
    id="$(compose ps -q backend)"
    status="$(docker inspect -f '{{.State.Health.Status}}' "$id" 2>/dev/null || echo starting)"
    [[ "$status" == healthy ]] && return 0
    sleep 5
  done
  return 1
}

log "Deploying tag $TAG (previous: ${PREV_TAG:-none})"
write_env "$TAG"
compose up -d --remove-orphans

if wait_healthy; then
  log "Backend healthy on $TAG"
  echo "$(date -u +%FT%TZ) $TAG" >> "$APP_DIR/deploy-history"
else
  log "Backend NOT healthy on $TAG"
  compose logs --tail=80 backend || true
  if [[ -n "$PREV_TAG" && "$PREV_TAG" != "$TAG" ]]; then
    log "Rolling back to $PREV_TAG"
    write_env "$PREV_TAG"
    compose up -d --remove-orphans
    if wait_healthy; then log "Rolled back to $PREV_TAG"; else log "Rollback is unhealthy too"; fi
  fi
  exit 1
fi

"$APP_DIR/bin/prune.sh"
