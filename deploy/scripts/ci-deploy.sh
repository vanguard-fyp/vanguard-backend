#!/usr/bin/env bash
# Forced command for the CI deploy key (see bootstrap-server.sh). Runs as root
# via sudo. Reads a tar stream on stdin containing:
#   TAG              the image tag (git sha)
#   images.tar.gz    `docker save` of vanguard-backend:TAG and vanguard-caddy:TAG
#   deploy/          this folder (compose file, scripts, systemd units)
# then loads the images and runs deploy.sh. Nothing else can be run with the key.
set -euo pipefail
umask 077
WORK="$(mktemp -d /var/tmp/vanguard-ci.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

tar -xf - -C "$WORK"
TAG="$(tr -d '[:space:]' < "$WORK/TAG")"
[[ "$TAG" =~ ^[0-9a-f]{7,40}$ ]] || { echo "bad tag: $TAG" >&2; exit 2; }
[[ -f "$WORK/images.tar.gz" && -f "$WORK/deploy/scripts/deploy.sh" ]] || { echo "incomplete upload" >&2; exit 2; }

echo "Loading images for $TAG"
gunzip -c "$WORK/images.tar.gz" | docker load
bash "$WORK/deploy/scripts/deploy.sh" "$TAG"
