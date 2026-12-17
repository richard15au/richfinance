# infra

OpenTofu/Terraform version of the local AWS resources: the `richfinance-uploads`
S3 bucket and the `csv-import-queue` SQS queue, both created on the local floci
container (`http://localhost:4566`). The AWS provider is pointed at floci with
path-style S3 addressing, credential/account validation skipped and the dummy
`lokal`/`lokal` keys — nothing here talks to a real cloud.

```bash
docker compose up -d floci
cd infra
tofu init
tofu apply
```

`tofu destroy` removes both resources; re-running `tofu apply` is idempotent.
Override the defaults (`aws_endpoint_url`, `aws_region`, `s3_bucket_name`,
`sqs_queue_name`) with `-var` or a `terraform.tfvars`.

## Azure container

The `richfinance-reports` blob container on floci-az is **not** managed here —
there is no Azure provider in this config. It is created by
`scripts/bootstrap-local-cloud.py`, which also creates the S3 bucket and SQS
queue, so the script alone is enough to bootstrap the lab. Use this directory
only if you prefer declarative IaC for the AWS side.
