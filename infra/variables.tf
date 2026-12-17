variable "aws_endpoint_url" {
  description = "floci endpoint serving the AWS APIs"
  type        = string
  default     = "http://localhost:4566"
}

variable "aws_region" {
  description = "Region floci is addressed with"
  type        = string
  default     = "us-east-1"
}

variable "aws_access_key_id" {
  description = "Dummy local access key accepted by floci"
  type        = string
  default     = "lokal"
}

variable "aws_secret_access_key" {
  description = "Dummy local secret key accepted by floci"
  type        = string
  sensitive   = true
  default     = "lokal"
}

variable "s3_bucket_name" {
  description = "Bucket for uploaded CSV files"
  type        = string
  default     = "richfinance-uploads"
}

variable "sqs_queue_name" {
  description = "Queue consumed by the CSV import worker"
  type        = string
  default     = "csv-import-queue"
}

variable "ricfinance_api_url" {
  description = "Backend the monthly audit lambda calls, as seen from inside floci"
  type        = string
  default     = "http://host.docker.internal:8000"
}

variable "security_mode" {
  description = "hardened keeps every guardrail on; vulnerable adds the intentionally misconfigured lab resources"
  type        = string
  default     = "hardened"

  validation {
    condition     = contains(["hardened", "vulnerable"], var.security_mode)
    error_message = "security_mode must be either \"hardened\" or \"vulnerable\"."
  }
}
