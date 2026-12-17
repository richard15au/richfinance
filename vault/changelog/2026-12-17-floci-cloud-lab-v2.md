---
title: Floci Cloud Lab v2 - IAM, S3->SQS Events, Lambda & EventBridge
tags: [changelog]
---
Spec: [[richfinance-cloud-lab-v2]]

- `infra/` (OpenTofu): added `iam`, `lambda`, `events` Floci endpoints; least-privilege IAM role & policy (`richfinance-lambda-role`, `richfinance-least-privilege-policy`); `aws_s3_bucket_notification` (`imports/*.csv` -> `csv-import-queue`) + SQS queue policy; `aws_lambda_function` (`richfinance-monthly-audit`); daily EventBridge rule + target (`richfinance-daily-audit`); `infra/outputs.tf`.
- `lambdas/monthly_audit/`: stdlib-only Lambda handler invoking `/api/alerts/scan` and `/api/reports/generate-monthly` + unit tests.
- `scripts/bootstrap-local-cloud.py`: idempotently provisions IAM role/policy, S3->SQS notification, Lambda function, and EventBridge schedule alongside S3/SQS/Azure Blob.
- `backend/app/routers/imports.py` & `backend/app/worker.py`: uploads to `imports/<account_id>/<uuid>.csv` with S3 metadata; worker parses both native S3 event SQS notifications and legacy JSON payloads, skipping duplicate `source_s3_key` rows idempotently.
- `README.md` & `infra/README.md`: added OpenTofu and AWS CLI (`--endpoint-url=http://localhost:4566`) commands.

Verified: `python3 -m compileall backend scripts lambdas` and Lambda module import pass.
Not verified: pytest, `tofu apply`, and live Floci invocation (run on the Ubuntu Server VM where Docker/venv are installed).
