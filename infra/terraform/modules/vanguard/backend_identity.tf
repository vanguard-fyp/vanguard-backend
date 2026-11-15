# Identity the backend container uses to send push jobs. Lightsail instances
# cannot assume IAM roles, so this is an IAM user whose only permission is
# sending to the push queue. Its access key is created outside Terraform
# (infra/server.sh backend-key) so the secret never lands in state.

resource "aws_iam_user" "backend" {
  name = "${local.name}-backend"
  path = "/${var.project}/"
}

data "aws_iam_policy_document" "backend_send" {
  statement {
    sid       = "SendPushJobs"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.push.arn]
  }
}

resource "aws_iam_user_policy" "backend_send" {
  name   = "send-push-jobs"
  user   = aws_iam_user.backend.name
  policy = data.aws_iam_policy_document.backend_send.json
}
