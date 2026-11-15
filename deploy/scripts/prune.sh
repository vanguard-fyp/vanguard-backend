#!/usr/bin/env bash
# Frees disk on the VM. Runs daily from vanguard-prune.timer and after every
# deploy. Keeps the newest $KEEP images of each app repo (for rollback);
# images used by a container are never removed.
set -euo pipefail
source "$(dirname "$0")/common.sh"
KEEP="${KEEP:-2}"

log "Disk before: $(disk_usage)"

in_use="$(docker ps -aq | xargs -r docker inspect -f '{{.Image}}' | sort -u)"

for repo in vanguard-backend vanguard-caddy; do
  # Image IDs, newest first, de-duplicated (one ID can carry several tags).
  mapfile -t ids < <(
    docker images --no-trunc --format '{{.Repository}} {{.ID}}' \
      | awk -v r="$repo" '$1 == r { print $2 }' \
      | awk '!seen[$0]++'
  )
  for id in "${ids[@]:KEEP}"; do
    if grep -qxF "$id" <<<"$in_use"; then continue; fi
    log "Removing old $repo image ${id:7:12}"
    docker rmi -f "$id" >/dev/null || true
  done
done

docker image prune -f >/dev/null                          # dangling layers
docker container prune -f --filter "until=72h" >/dev/null
docker builder prune -af --filter "until=72h" >/dev/null 2>&1 || true
journalctl --vacuum-size=200M >/dev/null 2>&1 || true
apt-get clean >/dev/null 2>&1 || true

log "Disk after: $(disk_usage)"
used_pct="$(df --output=pcent / | tail -1 | tr -dc '0-9')"
if (( used_pct >= 85 )); then
  log "WARNING: root disk is ${used_pct}% full"
  logger -p user.warning -t vanguard-prune "root disk ${used_pct}% full"
fi
