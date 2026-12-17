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
