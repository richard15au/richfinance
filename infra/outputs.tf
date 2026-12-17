output "s3_bucket_name" {
  description = "Bucket receiving the uploaded CSV files"
  value       = aws_s3_bucket.uploads.bucket
}

output "sqs_queue_url" {
  description = "Import queue the S3 notifications and the API publish to"
  value       = aws_sqs_queue.csv_import.id
}

output "lambda_role_arn" {
  description = "Least-privilege role assumed by the monthly audit lambda"
  value       = aws_iam_role.lambda.arn
}

output "lambda_function_name" {
  description = "Lambda invoked by the EventBridge rule"
  value       = aws_lambda_function.monthly_audit.function_name
}

output "event_rule_name" {
  description = "EventBridge rule scheduling the monthly audit"
  value       = aws_cloudwatch_event_rule.daily_audit.name
}

output "sqs_dlq_url" {
  description = "Dead-letter queue for messages the import worker keeps failing on"
  value       = aws_sqs_queue.csv_import_dlq.id
}

output "secrets_manager_secret_arn" {
  description = "Secret holding the synthetic lab values"
  value       = aws_secretsmanager_secret.app_secrets.arn
}

output "security_alerts_topic_arn" {
  description = "SNS topic security findings are published to"
  value       = aws_sns_topic.security_alerts.arn
}

output "monthly_audit_log_group_name" {
  description = "CloudWatch log group of the monthly audit lambda"
  value       = aws_cloudwatch_log_group.monthly_audit.name
}

output "overprivileged_role_arn" {
  description = "Wildcard lab role, only present when security_mode is vulnerable"
  value       = one(aws_iam_role.overprivileged_lab[*].arn)
}

output "public_exports_bucket_name" {
  description = "World-readable lab bucket, only present when security_mode is vulnerable"
  value       = one(aws_s3_bucket.public_exports[*].bucket)
}
