variable "region" {
  description = "AWS region. The organisation's policy only allows ap-southeast-2 for most services."
  type        = string
  default     = "ap-southeast-2"
}

variable "aws_profile" {
  description = "AWS CLI profile (null = default credential chain, e.g. in CI)."
  type        = string
  default     = null
}

variable "availability_zone" {
  description = "Lightsail availability zone."
  type        = string
  default     = "ap-southeast-2a"
}

variable "instance_bundle_id" {
  description = "Lightsail plan (medium_3_2 = 4 GB, public IPv4)."
  type        = string
  default     = "medium_3_2"
}

variable "api_domain" {
  description = "API hostname, e.g. api.example.tech (null = api.<ip>.sslip.io)."
  type        = string
  default     = null
}

variable "admin_ssh_public_key_file" {
  description = "Your SSH public key for the 'ubuntu' admin login."
  type        = string
  default     = "~/.ssh/id_ed25519.pub"
}

variable "supabase_url" {
  description = "Supabase project URL (set by infra/tf.sh from .env.production)."
  type        = string
}

variable "worker_zip_path" {
  description = "Built push worker zip (set by infra/tf.sh after building it)."
  type        = string
}

variable "secrets_version" {
  description = "Bump to push new worker secrets to SSM."
  type        = number
  default     = 1
}

variable "supabase_service_role_key" {
  description = "Worker's Supabase key (set by infra/tf.sh from .env.production; never stored in state)."
  type        = string
  sensitive   = true
  ephemeral   = true
  default     = null
}

variable "firebase_service_account_file" {
  description = "Path to the Firebase service-account JSON (kept outside the repo)."
  type        = string
  default     = null
}

variable "monthly_budget_usd" {
  description = "Monthly budget alert in USD."
  type        = number
  default     = 40
}

variable "budget_alert_emails" {
  description = "Budget alert recipients (empty = no budget)."
  type        = list(string)
  default     = []
}
