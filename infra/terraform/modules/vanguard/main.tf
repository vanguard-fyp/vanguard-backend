# Vanguard runtime infrastructure for one environment:
#   server.tf            Lightsail server, static IP, firewall
#   queue.tf             SQS push queue + dead-letter queue
#   secrets.tf           SSM SecureString parameters (write-only values)
#   backend_identity.tf  send-only IAM user for the backend
#   worker.tf            push worker Lambda, SQS trigger, scheduled sweep
#   budget.tf            monthly cost alert

data "aws_caller_identity" "current" {}

locals {
  name       = "${var.project}-${var.environment}"
  ssm_prefix = "/${var.project}/${var.environment}"
}
