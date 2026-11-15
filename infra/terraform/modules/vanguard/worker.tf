# Push worker: Lambda fed by SQS, plus a scheduled sweep for anything left
# pending. The code is built by cloud/push_worker/build_lambda.py before apply.

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "worker" {
  name               = "${local.name}-push-worker"
  path               = "/${var.project}/"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "worker" {
  statement {
    sid       = "ConsumePushQueue"
    actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
    resources = [aws_sqs_queue.push.arn]
  }

  statement {
    sid     = "ReadWorkerSecrets"
    actions = ["ssm:GetParameter"]
    resources = [
      aws_ssm_parameter.supabase_service_role_key.arn,
      aws_ssm_parameter.firebase_service_account.arn,
    ]
  }

  statement {
    sid       = "WriteOwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.worker.arn}:*"]
  }
}

resource "aws_iam_role_policy" "worker" {
  name   = "push-worker"
  role   = aws_iam_role.worker.id
  policy = data.aws_iam_policy_document.worker.json
}

# Created before the function so retention applies from the first invocation.
resource "aws_cloudwatch_log_group" "worker" {
  name              = "/aws/lambda/${local.name}-push"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "worker" {
  function_name    = "${local.name}-push"
  description      = "Sends queued push_jobs to phones through FCM"
  role             = aws_iam_role.worker.arn
  runtime          = "python3.12"
  architectures    = ["x86_64"]
  handler          = "lambda_function.handler"
  filename         = var.worker_zip_path
  source_code_hash = filebase64sha256(var.worker_zip_path)
  memory_size      = var.worker_memory_mb
  timeout          = var.worker_timeout_seconds

  environment {
    variables = {
      SUPABASE_URL                  = var.supabase_url
      SSM_SUPABASE_SERVICE_ROLE_KEY = aws_ssm_parameter.supabase_service_role_key.name
      SSM_FIREBASE_SERVICE_ACCOUNT  = aws_ssm_parameter.firebase_service_account.name
    }
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.worker.name
  }

  depends_on = [aws_iam_role_policy.worker]
}

resource "aws_lambda_event_source_mapping" "push_queue" {
  event_source_arn        = aws_sqs_queue.push.arn
  function_name           = aws_lambda_function.worker.arn
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = var.worker_max_concurrency
  }
}

resource "aws_cloudwatch_event_rule" "sweep" {
  name                = "${local.name}-push-sweep"
  description         = "Send push jobs left pending"
  schedule_expression = var.sweep_schedule
}

resource "aws_cloudwatch_event_target" "sweep" {
  rule  = aws_cloudwatch_event_rule.sweep.name
  arn   = aws_lambda_function.worker.arn
  input = jsonencode({ sweep = true })
}

resource "aws_lambda_permission" "sweep" {
  statement_id  = "AllowSweepSchedule"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.worker.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.sweep.arn
}
