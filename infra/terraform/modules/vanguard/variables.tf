variable "project" {
  description = "Project name, used as the first part of every resource name."
  type        = string
  default     = "vanguard"
}

variable "environment" {
  description = "Environment name (e.g. prod, dev). Part of every resource name."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,15}$", var.environment))
    error_message = "Use 2-16 lowercase letters, digits or hyphens."
  }
}

# --- Server (Lightsail) -------------------------------------------------------

variable "availability_zone" {
  description = "Lightsail availability zone, e.g. ap-southeast-2a."
  type        = string
}

variable "instance_bundle_id" {
  description = "Lightsail plan. medium_3_2 = 4 GB RAM, 2 vCPU, 80 GB SSD, public IPv4 (Sydney, 24 USD/month)."
  type        = string
  default     = "medium_3_2"
}

variable "instance_blueprint_id" {
  description = "Lightsail OS image."
  type        = string
  default     = "ubuntu_24_04"
}

variable "admin_ssh_public_key" {
  description = "Public key (contents) for the default 'ubuntu' admin login."
  type        = string
}

variable "ssh_allowed_cidrs" {
  description = "CIDRs allowed to reach SSH (22). GitHub-hosted runners have no fixed IPs, so the default is open; the server is key-only with fail2ban."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "api_domain" {
  description = "Public API hostname (an A record you create at your DNS provider). Null = api.<ip>.sslip.io."
  type        = string
  default     = null
}

# --- Push worker ---------------------------------------------------------------

variable "supabase_url" {
  description = "Supabase project URL for the push worker."
  type        = string
}

variable "worker_zip_path" {
  description = "Path to the built Lambda zip (cloud/push_worker/build_lambda.py)."
  type        = string
}

variable "worker_memory_mb" {
  description = "Push worker Lambda memory."
  type        = number
  default     = 512
}

variable "worker_timeout_seconds" {
  description = "Push worker Lambda timeout. The queue visibility timeout is 3x this."
  type        = number
  default     = 300
}

variable "worker_max_concurrency" {
  description = "Most Lambda instances the SQS trigger may run at once (minimum 2)."
  type        = number
  default     = 2

  validation {
    condition     = var.worker_max_concurrency >= 2
    error_message = "SQS event sources need a maximum concurrency of at least 2."
  }
}

variable "sweep_schedule" {
  description = "How often the worker sweeps for pending jobs."
  type        = string
  default     = "rate(5 minutes)"
}

variable "log_retention_days" {
  description = "CloudWatch log retention for the worker."
  type        = number
  default     = 14
}

# --- Secrets (write-only: sent to AWS, never stored in Terraform state) -------

variable "supabase_service_role_key" {
  description = "Supabase service-role key for the worker. Sent to SSM when secrets_version changes."
  type        = string
  sensitive   = true
  ephemeral   = true
  default     = null
}

variable "firebase_service_account_json" {
  description = "Firebase service-account key (JSON text) for the worker. Sent to SSM when secrets_version changes."
  type        = string
  sensitive   = true
  ephemeral   = true
  default     = null
}

variable "secrets_version" {
  description = "Bump this number to push new secret values to SSM."
  type        = number
  default     = 1
}

# --- Budget --------------------------------------------------------------------

variable "monthly_budget_usd" {
  description = "Monthly cost budget in USD (gross, before credits)."
  type        = number
  default     = 40
}

variable "budget_alert_emails" {
  description = "Who receives budget alerts. Empty = no budget is created."
  type        = list(string)
  default     = []
}
