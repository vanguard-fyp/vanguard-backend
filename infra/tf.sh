#!/usr/bin/env bash
# Terraform wrapper for infra/terraform/envs/<env> (default: prod).
#
#   bash infra/tf.sh init                 # first time (needs envs/prod/backend.hcl)
#   bash infra/tf.sh plan                 # builds the worker zip, then plans
#   bash infra/tf.sh apply
#   bash infra/tf.sh output -raw server_ip
#   TF_ENV=dev bash infra/tf.sh plan      # another environment folder
#
# Values that live in the backend env file are passed through TF_VAR_*:
#   SUPABASE_URL               -> supabase_url
#   SUPABASE_SERVICE_ROLE_KEY  -> supabase_service_role_key (write-only, never in state)
# To push new worker secrets, bump secrets_version in terraform.tfvars and apply.
set -euo pipefail
cd "$(dirname "$0")/.."

TF_ENV="${TF_ENV:-prod}"
DIR="infra/terraform/envs/$TF_ENV"
PROD_ENV_FILE="${PROD_ENV_FILE:-.env.$( [[ $TF_ENV == prod ]] && echo production || echo "$TF_ENV" )}"
ZIP="cloud/push_worker/dist/push-worker.zip"

[[ -d "$DIR" ]] || { echo "No Terraform environment at $DIR"; exit 1; }

env_value() {  # KEY from the env file, without sourcing it
  [[ -f "$PROD_ENV_FILE" ]] || return 0
  sed -n "s/^$1=//p" "$PROD_ENV_FILE" | tail -1 | tr -d '"'"'"'\r'
}

abs() { (cd "$(dirname "$1")" && echo "$(pwd -W 2>/dev/null || pwd)/$(basename "$1")"); }

cmd="${1:-plan}"
shift || true

case "$cmd" in
  init)
    [[ -f "$DIR/backend.hcl" ]] || { echo "Create $DIR/backend.hcl from backend.hcl.example first."; exit 1; }
    exec terraform -chdir="$DIR" init -backend-config=backend.hcl "$@"
    ;;
  fmt|validate|output|show|state|providers|version)
    exec terraform -chdir="$DIR" "$cmd" "$@"
    ;;
esac

if [[ "$cmd" == plan || "$cmd" == apply ]]; then
  uv run --no-project python cloud/push_worker/build_lambda.py
fi
[[ -f "$ZIP" ]] || { echo "Missing $ZIP (run: bash infra/tf.sh plan)"; exit 1; }
[[ -f "$PROD_ENV_FILE" ]] || { echo "Missing $PROD_ENV_FILE (copy .env.example.production)"; exit 1; }

export TF_VAR_worker_zip_path; TF_VAR_worker_zip_path="$(abs "$ZIP")"
export TF_VAR_supabase_url; TF_VAR_supabase_url="$(env_value SUPABASE_URL)"
export TF_VAR_supabase_service_role_key; TF_VAR_supabase_service_role_key="$(env_value SUPABASE_SERVICE_ROLE_KEY)"

exec terraform -chdir="$DIR" "$cmd" "$@"
