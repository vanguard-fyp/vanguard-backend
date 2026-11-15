#!/usr/bin/env bash
# One-time server setup (Lightsail, Ubuntu 24.04). Safe to re-run.
# Normally run by `bash infra/server.sh bootstrap`. By hand:
#   scp -r deploy ubuntu@<ip>:/tmp/vanguard-deploy
#   ssh ubuntu@<ip> sudo bash /tmp/vanguard-deploy/scripts/bootstrap-server.sh <api-host> "<ci-public-key>"
#
# <api-host>       e.g. api.13-250-1-2.sslip.io
# <ci-public-key>  the public half of the GitHub Actions deploy key (ssh-ed25519 ...)
set -euo pipefail
API_HOST="${1:?usage: bootstrap-server.sh <api-host> <ci-public-key>}"
CI_KEY="${2:?usage: bootstrap-server.sh <api-host> <ci-public-key>}"
SRC_DIR="$(cd "$(dirname "$0")/.." && pwd)"
source "$SRC_DIR/scripts/common.sh"
export DEBIAN_FRONTEND=noninteractive

log "Installing Docker Engine + compose plugin"
if ! command -v docker >/dev/null; then
  apt-get update
  apt-get install -y ca-certificates curl
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  codename="$(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")"
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $codename stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi

log "Docker log rotation"
mkdir -p /etc/docker
cat > /etc/docker/daemon.json <<'JSON'
{
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "3" },
  "live-restore": true
}
JSON
systemctl enable docker
systemctl restart docker

log "Security updates, fail2ban, SSH hardening"
apt-get install -y unattended-upgrades fail2ban
dpkg-reconfigure -f noninteractive unattended-upgrades
cat > /etc/ssh/sshd_config.d/90-vanguard.conf <<'SSH'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
MaxAuthTries 3
SSH
systemctl reload ssh || systemctl reload sshd
cat > /etc/fail2ban/jail.d/sshd.local <<'F2B'
[sshd]
enabled = true
maxretry = 5
findtime = 10m
bantime = 1h
F2B
systemctl enable --now fail2ban
systemctl restart fail2ban

log "2 GB swap (safety margin on the 4 GB plan)"
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  echo 'vm.swappiness=10' > /etc/sysctl.d/99-swappiness.conf
  sysctl -p /etc/sysctl.d/99-swappiness.conf
fi

log "Journal size cap"
mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nSystemMaxUse=200M\n' > /etc/systemd/journald.conf.d/size.conf
systemctl restart systemd-journald

log "Server config"
install -d -m 0755 "$APP_DIR"
printf 'API_HOST=%s\n' "$API_HOST" > "$SERVER_CONF"

log "CI deploy user (can only run ci-deploy.sh)"
id deploy >/dev/null 2>&1 || useradd --create-home --shell /bin/bash deploy
install -d -m 0700 -o deploy -g deploy /home/deploy/.ssh
printf 'restrict,command="sudo -n %s/bin/ci-deploy.sh" %s\n' "$APP_DIR" "$CI_KEY" \
  > /home/deploy/.ssh/authorized_keys
chown deploy:deploy /home/deploy/.ssh/authorized_keys
chmod 0600 /home/deploy/.ssh/authorized_keys
echo "deploy ALL=(root) NOPASSWD: $APP_DIR/bin/ci-deploy.sh" > /etc/sudoers.d/vanguard-deploy
chmod 0440 /etc/sudoers.d/vanguard-deploy
visudo -cf /etc/sudoers.d/vanguard-deploy

log "Installing app files and prune timer"
bash "$SRC_DIR/scripts/install-files.sh"
systemctl daemon-reload
systemctl enable --now vanguard-prune.timer

if [[ ! -f "$APP_DIR/.env.production" ]]; then
  log "Next: upload the backend env file to $APP_DIR/.env.production (mode 600), then push to main."
else
  log "Bootstrap done. Push to main to deploy."
fi
