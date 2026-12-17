# infra

OpenTofu/Terraform version of the local AWS lab, all on the local floci container
(`http://localhost:4566`). The AWS provider is pointed at floci with path-style
S3 addressing, credential/account validation skipped and the dummy `lokal`/`lokal`
keys — nothing here talks to a real cloud.

| Resource | Name | What it does |
| --- | --- | --- |
| `aws_s3_bucket` | `richfinance-uploads` | holds the uploaded CSVs under `imports/<account_id>/<uuid>.csv` |
| `aws_sqs_queue` | `csv-import-queue` | the queue `app.worker` long-polls |
| `aws_iam_role` | `richfinance-lambda-role` | assumed by the audit lambda |
| `aws_iam_policy` | `richfinance-least-privilege-policy` | `s3:GetObject`/`s3:PutObject` on the bucket, `sqs:ReceiveMessage`/`sqs:DeleteMessage`/`sqs:GetQueueAttributes` on the queue |
| `aws_sqs_queue_policy` | — | lets S3 `sqs:SendMessage` into the queue |
| `aws_s3_bucket_notification` | — | sends `s3:ObjectCreated:*` for `imports/` + `.csv` to the queue |
| `aws_lambda_function` | `richfinance-monthly-audit` | `lambdas/monthly_audit/handler.py`, zipped by `archive_file`, runtime `python3.11` |
| `aws_cloudwatch_event_rule` + target + lambda permission | `richfinance-daily-audit` | `rate(1 day)`, invokes the lambda |
| `aws_sqs_queue` + redrive policy | `csv-import-dlq` | dead-letters after `maxReceiveCount = 3` |
| `aws_s3_bucket_versioning` | `richfinance-uploads` | `Enabled` |
| `aws_s3_bucket_public_access_block` | `richfinance-uploads` | 4 flags, on in `hardened`, off in `vulnerable` |
| `aws_secretsmanager_secret` + version | `richfinance/app-secrets` | synthetic local-only values |
| `aws_sns_topic` | `richfinance-security-alerts` | security findings |
| `aws_cloudwatch_log_group` | `/aws/lambda/richfinance-monthly-audit` | 14-day retention |
| `aws_iam_role` + `aws_iam_policy` (vulnerable only) | `richfinance-dev-overprivileged` | wildcard `Action: "*"` `Resource: "*"`, lab use only |
| `aws_s3_bucket` + bucket policy (vulnerable only) | `richfinance-public-exports` | no public access block, `Principal: "*"` `s3:GetObject` |

## Apply

```bash
docker compose up -d floci
cd infra
tofu init
tofu apply
```

`tofu destroy` removes everything; re-running `tofu apply` is idempotent. Override
`aws_endpoint_url`, `aws_region`, `s3_bucket_name`, `sqs_queue_name` and
`ricfinance_api_url` (the backend the lambda calls, default
`http://host.docker.internal:8000`) with `-var` or a `terraform.tfvars`.

`security_mode` (`hardened`, the default, or `vulnerable`) switches the lab
profile; `scripts/security-audit.py` audits the result:

```bash
tofu apply -var="security_mode=vulnerable"   # adds the misconfigured lab resources
tofu apply -var="security_mode=hardened"     # guardrails back on, lab resources removed
```

See [`docs/SECURITY-LAB.md`](../docs/SECURITY-LAB.md) for the Red Team / Blue
Team walkthrough.

## Inspect with the AWS CLI

The CLI accepts the dummy local credentials too; every command below hits floci:

```bash
export AWS_ACCESS_KEY_ID=lokal AWS_SECRET_ACCESS_KEY=lokal AWS_DEFAULT_REGION=us-east-1

aws --endpoint-url=http://localhost:4566 iam list-roles
aws --endpoint-url=http://localhost:4566 iam list-attached-role-policies --role-name richfinance-lambda-role
aws --endpoint-url=http://localhost:4566 iam list-role-policies --role-name richfinance-lambda-role
aws --endpoint-url=http://localhost:4566 s3api get-bucket-notification-configuration --bucket richfinance-uploads
aws --endpoint-url=http://localhost:4566 sqs get-queue-attributes --queue-url http://localhost:4566/000000000000/csv-import-queue --attribute-names Policy
aws --endpoint-url=http://localhost:4566 lambda list-functions
aws --endpoint-url=http://localhost:4566 lambda invoke --function-name richfinance-monthly-audit /tmp/audit.json
aws --endpoint-url=http://localhost:4566 events list-rules
aws --endpoint-url=http://localhost:4566 events list-targets-by-rule --rule richfinance-daily-audit
```

`lambda invoke` writes the handler's summary to `/tmp/audit.json`:

```json
{"statusCode": 200, "alerts_scanned": 4, "report_month": "2026-01", "ok": true}
```

The backend has to be running (`uvicorn app.main:app`) for the lambda to reach
it; `RICHFINANCE_API_URL` is what it calls. The same resources show up in
floci-ui at <http://localhost:4500>.

## Azure container

The `richfinance-reports` blob container on floci-az is **not** managed here —
there is no Azure provider in this config. It is created by
`scripts/bootstrap-local-cloud.py`, which also creates everything above and works
without OpenTofu, so the script alone is enough to bootstrap the lab. Use this
directory only if you prefer declarative IaC for the AWS side.
