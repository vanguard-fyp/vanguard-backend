# Worker secrets in SSM Parameter Store (SecureString, AWS-managed key).
# The values are write-only: Terraform sends them to AWS but never stores them
# in state or plan files. Bump var.secrets_version to push new values.

resource "aws_ssm_parameter" "supabase_service_role_key" {
  name             = "${local.ssm_prefix}/supabase-service-role"
  description      = "Supabase service-role key for the push worker"
  type             = "SecureString"
  value_wo         = var.supabase_service_role_key
  value_wo_version = var.secrets_version
}

resource "aws_ssm_parameter" "firebase_service_account" {
  name             = "${local.ssm_prefix}/firebase-service-account"
  description      = "Firebase service-account key (JSON) for the push worker"
  type             = "SecureString"
  value_wo         = var.firebase_service_account_json
  value_wo_version = var.secrets_version
}
