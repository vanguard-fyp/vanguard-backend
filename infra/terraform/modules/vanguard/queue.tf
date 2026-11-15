# The API sends {"job_id"} to the push queue; the worker Lambda consumes it.
# After 3 failed receives a message moves to the dead-letter queue.

resource "aws_sqs_queue" "push_dlq" {
  name                      = "${local.name}-push-dlq"
  message_retention_seconds = 1209600 # 14 days to inspect failures
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue" "push" {
  name                       = "${local.name}-push"
  visibility_timeout_seconds = var.worker_timeout_seconds * 3
  message_retention_seconds  = 86400 # push jobs expire within a day anyway
  receive_wait_time_seconds  = 20
  sqs_managed_sse_enabled    = true

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.push_dlq.arn
    maxReceiveCount     = 3
  })
}

resource "aws_sqs_queue_redrive_allow_policy" "push_dlq" {
  queue_url = aws_sqs_queue.push_dlq.id
  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns   = [aws_sqs_queue.push.arn]
  })
}
