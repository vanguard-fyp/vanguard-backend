provider "aws" {
  region  = var.region
  profile = var.aws_profile

  default_tags {
    tags = {
      Project     = "vanguard"
      Environment = "prod"
      ManagedBy   = "terraform"
      Repository  = "vanguard-fyp/vanguard-backend"
    }
  }
}

module "vanguard" {
  source = "../../modules/vanguard"

  environment       = "prod"
  availability_zone = var.availability_zone
  api_domain        = var.api_domain

  instance_bundle_id   = var.instance_bundle_id
  admin_ssh_public_key = trimspace(file(pathexpand(var.admin_ssh_public_key_file)))

  supabase_url    = var.supabase_url
  worker_zip_path = var.worker_zip_path

  # Write-only: only read when secrets_version changes (see infra/tf.sh).
  secrets_version               = var.secrets_version
  supabase_service_role_key     = var.supabase_service_role_key
  firebase_service_account_json = var.firebase_service_account_file == null ? null : file(pathexpand(var.firebase_service_account_file))

  monthly_budget_usd  = var.monthly_budget_usd
  budget_alert_emails = var.budget_alert_emails
}
