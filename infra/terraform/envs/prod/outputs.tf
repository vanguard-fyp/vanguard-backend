output "server_name" {
  value = module.vanguard.server_name
}

output "server_ip" {
  value = module.vanguard.server_ip
}

output "api_host" {
  value = module.vanguard.api_host
}

output "dns_record" {
  value = module.vanguard.dns_record
}

output "push_queue_url" {
  value = module.vanguard.push_queue_url
}

output "push_dlq_url" {
  value = module.vanguard.push_dlq_url
}

output "backend_iam_user" {
  value = module.vanguard.backend_iam_user
}

output "worker_function_name" {
  value = module.vanguard.worker_function_name
}

output "worker_log_group" {
  value = module.vanguard.worker_log_group
}
