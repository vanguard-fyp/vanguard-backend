output "server_name" {
  description = "Lightsail instance name."
  value       = aws_lightsail_instance.api.name
}

output "server_ip" {
  description = "Static public IPv4 of the server."
  value       = local.server_ip
}

output "api_host" {
  description = "Public API hostname served by Caddy."
  value       = local.api_host
}

output "dns_record" {
  description = "DNS record to create at your domain provider (null when using sslip.io)."
  value       = var.api_domain == null ? null : "A  ${var.api_domain}  ->  ${local.server_ip}"
}

output "push_queue_url" {
  description = "PUSH_SQS_QUEUE_URL for the backend."
  value       = aws_sqs_queue.push.url
}

output "push_dlq_url" {
  description = "Dead-letter queue for push jobs that failed 3 times."
  value       = aws_sqs_queue.push_dlq.url
}

output "backend_iam_user" {
  description = "IAM user whose access key the backend uses (send-only to the push queue)."
  value       = aws_iam_user.backend.name
}

output "worker_function_name" {
  description = "Push worker Lambda."
  value       = aws_lambda_function.worker.function_name
}

output "worker_log_group" {
  description = "Push worker logs."
  value       = aws_cloudwatch_log_group.worker.name
}

output "account_id" {
  description = "AWS account the stack is deployed to."
  value       = data.aws_caller_identity.current.account_id
}
