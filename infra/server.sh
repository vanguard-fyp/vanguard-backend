#!/usr/bin/env bash
# Server-side tasks that are not infrastructure (Terraform creates the
# resources; this configures the server and handles keys). Reads Terraform
# outputs, so run `bash infra/tf.sh apply` first.
#
#   bash infra/server.sh backend-key   # access key for the backend's send-only IAM user
#   bash infra/server.sh ci-key        # GitHub Actions deploy key + the values for GitHub
#   bash infra/server.sh bootstrap     # one-time server setup over SSH, then uploads the env file
#   bash infra/server.sh env           # upload .env.production and restart the backend
#   bash infra/server.sh status        # server, health, queue depth, dead letters
#   bash infra/server.sh ssh           # admin shell on the server
set -euo pipefail
cd "$(dirname "$0")/.."
export AWS_PAGER=""
export AWS_PROFILE="${AWS_PROFILE:-fyp-dev}"
export AWS_REGION="${AWS_REGION:-ap-southeast-2}" AWS_DEFAULT_REGION="${AWS_REGION:-ap-southeast-2}"
PROD_ENV_FILE="${PROD_ENV_FILE:-.env.production}"
CI_KEY=infra/ci_deploy_key            # git-ignored

say() { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }
out() { bash infra/tf.sh output -raw "$1"; }
SSH_OPTS=(-o StrictHostKeyChecking=accept-new)
ssh_admin() { ssh "${SSH_OPTS[@]}" "ubuntu@$(out server_ip)" "$@"; }

cmd_backend_key() {
  say "Access key for $(out backend_iam_user)"
  local user; user="$(out backend_iam_user)"
  if [[ "$(aws iam list-access-keys --user-name "$user" --query 'length(AccessKeyMetadata)' --output text)" != 0 ]]; then
    echo "A key already exists. To rotate: create a new one, update $PROD_ENV_FILE, run 'env', then delete the old key in IAM."
    return
  fi
  echo "Paste these into $PROD_ENV_FILE now (the secret is shown only once):"
  aws iam create-access-key --user-name "$user" \
    --query 'AccessKey.[join(`=`, [`AWS_ACCESS_KEY_ID`, AccessKeyId]), join(`=`, [`AWS_SECRET_ACCESS_KEY`, SecretAccessKey])]' \
    --output text | tr '\t' '\n'
  echo "PUSH_DISPATCH_MODE=sqs"
  echo "PUSH_SQS_QUEUE_URL=$(out push_queue_url)"
}

cmd_ci_key() {
  say "GitHub Actions deploy key"
  [[ -f "$CI_KEY" ]] || ssh-keygen -q -t ed25519 -N "" -C "github-actions-deploy" -f "$CI_KEY"
  local ip host; ip="$(out server_ip)"; host="$(out api_host)"
  cat <<EOF
vanguard-backend → Settings → Secrets and variables → Actions:
  Secret   DEPLOY_SSH_KEY      = contents of $CI_KEY (private key)
  Secret   DEPLOY_KNOWN_HOSTS  = output of: ssh-keyscan -t ed25519 $ip
  Variable SERVER_IP           = $ip
  Variable API_HOST            = $host
EOF
}

cmd_env() {
  say "Uploading $PROD_ENV_FILE"
  [[ -f "$PROD_ENV_FILE" ]] || { echo "Missing $PROD_ENV_FILE"; exit 1; }
  scp "${SSH_OPTS[@]}" "$PROD_ENV_FILE" "ubuntu@$(out server_ip):/tmp/vanguard.env"
  ssh_admin 'sudo install -m 600 -o root -g root /tmp/vanguard.env /opt/vanguard/.env.production && rm -f /tmp/vanguard.env
    if [ -f /opt/vanguard/compose.env ]; then
      cd /opt/vanguard && sudo docker compose --env-file compose.env up -d --force-recreate backend
    fi'
  echo "Uploaded (backend restarted if it was running)."
}

cmd_bootstrap() {
  say "Bootstrapping the server"
  local host ip; host="$(out api_host)"; ip="$(out server_ip)"
  if [[ "$host" != *.sslip.io ]]; then
    local resolved; resolved="$(nslookup "$host" 2>/dev/null | awk '/^Address/ {a=$2} END {print a}')"
    [[ "$resolved" == "$ip" ]] || { echo "$host does not resolve to $ip yet (got '${resolved:-nothing}'). Add the DNS A record first."; exit 1; }
  fi
  [[ -f "$CI_KEY.pub" ]] || cmd_ci_key
  ssh_admin "rm -rf /tmp/vanguard-deploy"
  scp "${SSH_OPTS[@]}" -r deploy "ubuntu@$ip:/tmp/vanguard-deploy"
  ssh_admin "sudo bash /tmp/vanguard-deploy/scripts/bootstrap-server.sh '$host' '$(cat "$CI_KEY.pub")'"
  cmd_env
}

cmd_status() {
  say "Status"
  local fn dlq q; q="$(out push_queue_url)"; dlq="$(out push_dlq_url)"; fn="$(out worker_function_name)"
  echo "Server: $(aws lightsail get-instance-state --instance-name "$(out server_name)" --query state.name --output text) $(out server_ip)"
  printf 'Health: '; curl -fsS --max-time 10 "https://$(out api_host)/health" && echo || echo "not reachable"
  echo "Queue:  $(aws sqs get-queue-attributes --queue-url "$q" --attribute-names ApproximateNumberOfMessages --query Attributes.ApproximateNumberOfMessages --output text) waiting"
  echo "DLQ:    $(aws sqs get-queue-attributes --queue-url "$dlq" --attribute-names ApproximateNumberOfMessages --query Attributes.ApproximateNumberOfMessages --output text) failed"
  echo "Worker logs: MSYS_NO_PATHCONV=1 aws logs tail $(out worker_log_group) --follow  (function $fn)"
}

case "${1:-}" in
  backend-key) cmd_backend_key ;;
  ci-key) cmd_ci_key ;;
  bootstrap) cmd_bootstrap ;;
  env) cmd_env ;;
  status) cmd_status ;;
  ssh) ssh_admin ;;
  *) sed -n '2,13p' "$0"; exit 1 ;;
esac
