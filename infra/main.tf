terraform {
  required_version = ">= 1.6"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.4"
    }
  }
}

# Everything points at the local floci container (AWS_ENDPOINT_URL); no cloud
# credentials are needed, the keys below are the dummy local ones.
provider "aws" {
  region                      = var.aws_region
  access_key                  = var.aws_access_key_id
  secret_key                  = var.aws_secret_access_key
  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = true
  s3_use_path_style           = true

  endpoints {
    s3             = var.aws_endpoint_url
    sqs            = var.aws_endpoint_url
    iam            = var.aws_endpoint_url
    lambda         = var.aws_endpoint_url
    events         = var.aws_endpoint_url
    secretsmanager = var.aws_endpoint_url
    sns            = var.aws_endpoint_url
    logs           = var.aws_endpoint_url
  }
}

resource "aws_s3_bucket" "uploads" {
  bucket = var.s3_bucket_name
}

resource "aws_s3_bucket_versioning" "uploads" {
  bucket = aws_s3_bucket.uploads.id

  versioning_configuration {
    status = "Enabled"
  }
}

# The four public access guardrails. In vulnerable mode they are all off, so the
# S3 findings of scripts/security-audit.py have something to report.
resource "aws_s3_bucket_public_access_block" "uploads" {
  bucket = aws_s3_bucket.uploads.id

  block_public_acls       = var.security_mode == "hardened"
  block_public_policy     = var.security_mode == "hardened"
  ignore_public_acls      = var.security_mode == "hardened"
  restrict_public_buckets = var.security_mode == "hardened"
}

resource "aws_sqs_queue" "csv_import_dlq" {
  name = "csv-import-dlq"
}

resource "aws_sqs_queue" "csv_import" {
  name = var.sqs_queue_name

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.csv_import_dlq.arn
    maxReceiveCount     = 3
  })
}

# Least privilege: the lambda role (and, in a real deployment, the csv worker)
# only reads/writes uploaded CSVs and consumes the import queue.
resource "aws_iam_role" "lambda" {
  name = "richfinance-lambda-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Action    = "sts:AssumeRole"
        Principal = { Service = "lambda.amazonaws.com" }
      },
    ]
  })
}

resource "aws_iam_policy" "least_privilege" {
  name        = "richfinance-least-privilege-policy"
  description = "Read/write uploaded CSVs and consume the import queue"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = "${aws_s3_bucket.uploads.arn}/*"
      },
      {
        Effect   = "Allow"
        Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
        Resource = aws_sqs_queue.csv_import.arn
      },
    ]
  })
}

resource "aws_iam_role_policy_attachment" "lambda" {
  role       = aws_iam_role.lambda.name
  policy_arn = aws_iam_policy.least_privilege.arn
}

# S3 may hand ObjectCreated events for uploaded CSVs to the import queue.
resource "aws_sqs_queue_policy" "s3_events" {
  queue_url = aws_sqs_queue.csv_import.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "s3.amazonaws.com" }
        Action    = "sqs:SendMessage"
        Resource  = aws_sqs_queue.csv_import.arn
        Condition = {
          ArnEquals = { "aws:SourceArn" = aws_s3_bucket.uploads.arn }
        }
      },
    ]
  })
}

resource "aws_s3_bucket_notification" "csv_uploads" {
  bucket = aws_s3_bucket.uploads.id

  queue {
    queue_arn     = aws_sqs_queue.csv_import.arn
    events        = ["s3:ObjectCreated:*"]
    filter_prefix = "imports/"
    filter_suffix = ".csv"
  }

  depends_on = [aws_sqs_queue_policy.s3_events]
}

data "archive_file" "monthly_audit" {
  type        = "zip"
  source_file = "${path.module}/../lambdas/monthly_audit/handler.py"
  output_path = "${path.module}/build/monthly_audit.zip"
}

resource "aws_lambda_function" "monthly_audit" {
  function_name    = "richfinance-monthly-audit"
  role             = aws_iam_role.lambda.arn
  handler          = "handler.lambda_handler"
  runtime          = "python3.11"
  filename         = data.archive_file.monthly_audit.output_path
  source_code_hash = data.archive_file.monthly_audit.output_base64sha256
  timeout          = 60

  environment {
    variables = {
      RICHFINANCE_API_URL = var.ricfinance_api_url
    }
  }
}

resource "aws_cloudwatch_event_rule" "daily_audit" {
  name                = "richfinance-daily-audit"
  description         = "Daily anomaly scan and monthly report archive"
  schedule_expression = "rate(1 day)"
}

resource "aws_cloudwatch_event_target" "monthly_audit" {
  rule = aws_cloudwatch_event_rule.daily_audit.name
  arn  = aws_lambda_function.monthly_audit.arn
}

resource "aws_lambda_permission" "allow_events" {
  statement_id  = "AllowEventBridgeInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.monthly_audit.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.daily_audit.arn
}

# Only synthetic local values: the lab never stores real credentials.
resource "aws_secretsmanager_secret" "app_secrets" {
  name        = "richfinance/app-secrets"
  description = "Synthetic local-only values for the lab"
}

resource "aws_secretsmanager_secret_version" "app_secrets" {
  secret_id = aws_secretsmanager_secret.app_secrets.id

  secret_string = jsonencode({
    db_user = "postgres"
    mode    = "synthetic-local"
  })
}

resource "aws_sns_topic" "security_alerts" {
  name = "richfinance-security-alerts"
}

resource "aws_cloudwatch_log_group" "monthly_audit" {
  name              = "/aws/lambda/richfinance-monthly-audit"
  retention_in_days = 14
}

# --- Vulnerable lab (security_mode == "vulnerable" only) ---------------------
# Deliberately misconfigured, local-only resources for the Red/Blue exercises in
# docs/SECURITY-LAB.md. Nothing here may be copied into a real AWS account.

resource "aws_iam_role" "overprivileged_lab" {
  count = var.security_mode == "vulnerable" ? 1 : 0

  name = "richfinance-dev-overprivileged"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Action    = "sts:AssumeRole"
        Principal = { Service = "lambda.amazonaws.com" }
      },
    ]
  })
}

resource "aws_iam_policy" "overprivileged_lab" {
  count = var.security_mode == "vulnerable" ? 1 : 0

  name        = "richfinance-dev-overprivileged-policy"
  description = "Intentionally over-privileged lab policy: every action on every resource"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "*"
        Resource = "*"
      },
    ]
  })
}

resource "aws_iam_role_policy_attachment" "overprivileged_lab" {
  count = var.security_mode == "vulnerable" ? 1 : 0

  role       = aws_iam_role.overprivileged_lab[0].name
  policy_arn = aws_iam_policy.overprivileged_lab[0].arn
}

# No aws_s3_bucket_public_access_block for this bucket, on purpose.
resource "aws_s3_bucket" "public_exports" {
  count = var.security_mode == "vulnerable" ? 1 : 0

  bucket = "richfinance-public-exports"
}

resource "aws_s3_bucket_policy" "public_exports" {
  count = var.security_mode == "vulnerable" ? 1 : 0

  bucket = aws_s3_bucket.public_exports[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = "*"
        Action    = "s3:GetObject"
        Resource  = "${aws_s3_bucket.public_exports[0].arn}/*"
      },
    ]
  })
}
