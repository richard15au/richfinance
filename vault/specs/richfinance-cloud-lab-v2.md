---
title: RichFinance Floci Cloud Lab v2 - IAM, S3->SQS Events, Lambda & EventBridge
status: ready
tags: [spec]
---

## Goal
Expand the 100% local Floci multi-cloud lab so it mirrors real production AWS + Azure architecture: IAM least-privilege roles/policies, S3-to-SQS event notifications on CSV upload, a local AWS Lambda function triggered by EventBridge on a schedule to run anomaly scans & monthly report archival to Floci-AZ Azure Blob, all provisioned via OpenTofu (`infra/`) and `scripts/bootstrap-local-cloud.py`.

## Scope
- In:
  - `infra/` (OpenTofu/Terraform): add `iam`, `lambda`, `events` (EventBridge) endpoints pointed at `floci`; create `aws_iam_role` + `aws_iam_policy` for RichFinance Lambda & worker (S3 read/write on `richfinance-uploads`, SQS consume on `csv-import-queue`); `aws_s3_bucket_notification` sending `s3:ObjectCreated:*` (`imports/` prefix, `.csv` suffix) to `csv-import-queue` + SQS queue policy; `aws_lambda_function` (`richfinance-monthly-audit`) packaged from `lambdas/monthly_audit/handler.py`; `aws_cloudwatch_event_rule` (`rate(1 day)` / cron) + `aws_cloudwatch_event_target` invoking the Lambda.
  - `lambdas/monthly_audit/handler.py`: stdlib-only Python Lambda handler that calls the FastAPI backend (`POST /api/alerts/scan` and `POST /api/reports/generate-monthly` via `urllib.request`, target URL from `RICHFINANCE_API_URL` env var defaulting to `http://host.docker.internal:8000`) and returns a structured summary JSON.
  - `scripts/bootstrap-local-cloud.py`: idempotently create/configure the same IAM role+policy, S3->SQS bucket notification, Lambda function (zipped in-memory from `lambdas/monthly_audit/handler.py`), and EventBridge rule+target against local Floci (gracefully logging if a specific Floci endpoint is unavailable so bootstrap never breaks).
  - `backend/app/worker.py`: support BOTH native S3 event notification SQS payloads (`Records[0].s3.object.key`, extracting `account_id` from S3 object metadata or key prefix `imports/<account_id>/<uuid>.csv`) AND the existing direct JSON payload (`{s3_key, account_id}`).
  - `backend/app/routers/imports.py`: upload CSV to `imports/<account_id>/<uuid>.csv` with S3 object `Metadata={"account_id": str(account_id)}` so S3->SQS event notifications carry the account ID automatically (keep direct SQS fallback behind an env flag or only when S3 notification isn't configured, avoiding duplicate imports via idempotent `source_s3_key` check in `process_import`).
  - `backend/tests/test_worker_s3_event.py` and `lambdas/monthly_audit/test_handler.py`: unit tests covering S3 event SQS parsing, idempotent duplicate `source_s3_key` skipping, and Lambda handler with mocked HTTP.
  - `README.md` & `infra/README.md`: document `tofu init && tofu apply`, `aws --endpoint-url=http://localhost:4566` CLI inspection commands (IAM, S3 notifications, SQS, Lambda invoke, EventBridge rules), and how to see them in Floci UI.
- Out: real cloud credentials, external network calls, frontend changes.

## Acceptance checks
- [ ] `python3 -m compileall backend scripts lambdas` passes
- [ ] `infra/main.tf` defines IAM role/policy, S3->SQS bucket notification, Lambda function, and EventBridge rule/target
- [ ] `backend/app/worker.py` parses both S3 event notifications and legacy `{s3_key, account_id}` payloads, and skips duplicate `source_s3_key`
- [ ] Unit tests written for S3 event parsing, duplicate import guard, and Lambda handler
- [ ] `README.md` and `infra/README.md` document the AWS CLI + OpenTofu workflow

## Tasks (orchestrator ticks these off as it goes)
- [ ] Implementation with tests
- [ ] Review and checks
- [ ] Changelog note
- [ ] PR opened
