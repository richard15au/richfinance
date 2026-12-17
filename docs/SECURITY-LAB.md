# Security lab — Red Team vs Blue Team on the local cloud

A hands-on, entirely local cloud-security exercise: break into an intentionally
misconfigured **Floci** (AWS) + **Floci-AZ** (Azure Blob) lab, audit it with a
Prowler-style scanner, then remediate it until the audit is green.

Nothing here touches a real cloud account; every value is synthetic and the
credentials are the dummy `lokal`/`lokal` pair floci accepts.

| Tool | What it does |
| --- | --- |
| `scripts/bootstrap-local-cloud.py --mode hardened\|vulnerable` | provisions the lab (idempotent) |
| `infra/` (`tofu apply -var="security_mode=..."`) | the same AWS side as OpenTofu code |
| `scripts/security-audit.py` | local CSPM scanner, `PASS`/`FAIL` table or `--json` |

## What the lab contains

Always created (production guardrails):

| Resource | AWS name |
| --- | --- |
| SQS dead-letter queue | `csv-import-dlq` |
| SQS redrive policy on `csv-import-queue` | `maxReceiveCount = 3` |
| S3 bucket versioning | `richfinance-uploads` (`Enabled`) |
| S3 public access block | `richfinance-uploads` (4 flags, on in `hardened`) |
| Secrets Manager secret | `richfinance/app-secrets` |
| SNS topic | `richfinance-security-alerts` |
| CloudWatch log group | `/aws/lambda/richfinance-monthly-audit` (14 days) |

Only in `vulnerable` mode — deliberately misconfigured:

| Resource | AWS name | Why it is bad |
| --- | --- | --- |
| IAM role + policy | `richfinance-dev-overprivileged` | `Action: "*"` on `Resource: "*"` |
| S3 bucket + policy | `richfinance-public-exports` | no public access block, `Principal: "*"` `s3:GetObject` |

## Prerequisites

```bash
docker compose up -d floci floci-az floci-ui
python scripts/bootstrap-local-cloud.py --mode hardened   # baseline, once
```

Everything below uses the AWS CLI pointed at floci:

```bash
export AWS_ACCESS_KEY_ID=lokal AWS_SECRET_ACCESS_KEY=lokal AWS_DEFAULT_REGION=us-east-1
export AWS_ENDPOINT_URL=http://localhost:4566
```

## Phase A — spin up vulnerable mode

```bash
python scripts/bootstrap-local-cloud.py --mode vulnerable
```

Declarative equivalent (the AWS side only):

```bash
cd infra && tofu init && tofu apply -var="security_mode=vulnerable"
```

The bootstrap prints `created` / `already existed` per step and warns instead of
failing when floci does not serve a call.

## Phase B — Red Team recon

Enumerate what you can reach with the anonymous dummy credentials. Every command
below talks to floci only.

1. **Who am I and what roles exist?**

   ```bash
   aws iam list-roles --query 'Roles[].RoleName' --output text
   ```

   `richfinance-dev-overprivileged` shows up next to the honest
   `richfinance-lambda-role`.

2. **Read the over-privileged policy.**

   ```bash
   aws iam list-role-policies --role-name richfinance-dev-overprivileged
   aws iam get-role-policy --role-name richfinance-dev-overprivileged \
     --policy-name richfinance-dev-overprivileged-policy
   aws iam list-attached-role-policies --role-name richfinance-dev-overprivileged
   ```

   The document grants `Action: "*"` on `Resource: "*"`: full control of the
   account, including every other bucket, queue and secret.

3. **Find the world-readable buckets.**

   ```bash
   aws s3api list-buckets --query 'Buckets[].Name' --output text
   aws s3api get-bucket-policy --bucket richfinance-public-exports
   aws s3api get-public-access-block --bucket richfinance-public-exports   # NoSuchPublicAccessBlockConfiguration
   ```

4. **Exfiltrate the synthetic export.**

   ```bash
   aws s3 ls s3://richfinance-public-exports/
   aws s3 cp s3://richfinance-public-exports/sample-export.csv -
   ```

5. **Dump the secret the wildcard policy can read.**

   ```bash
   aws secretsmanager list-secrets --query 'SecretList[].Name' --output text
   aws secretsmanager get-secret-value --secret-id richfinance/app-secrets \
     --query SecretString --output text
   ```

   ```json
   {"db_user": "postgres", "mode": "synthetic-local"}
   ```

6. **Confirm the one queue control the lab keeps.**

   ```bash
   aws sqs get-queue-attributes \
     --queue-url http://localhost:4566/000000000000/csv-import-queue \
     --attribute-names All
   ```

   `RedrivePolicy` points at `csv-import-dlq` with `maxReceiveCount: 3`, so a
   message the worker keeps failing on lands in the dead-letter queue instead of
   being retried forever. The dead-letter queue and the versioning of
   `richfinance-uploads` are provisioned in both modes.

7. **Check the Azure Blob container access level.**

   ```bash
   python -c "
   from azure.storage.blob import BlobServiceClient
   connection_string = 'DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;BlobEndpoint=http://localhost:4577/devstoreaccount1'
   service = BlobServiceClient.from_connection_string(connection_string)
   print(service.get_container_client('richfinance-reports').get_container_properties().public_access)
   "
   ```

   `None` means private — this is the one control that is already right.

Every resource is also browsable in floci-ui at <http://localhost:4500>.

## Phase C — automated audit

```bash
python scripts/security-audit.py
```

Expected shape in vulnerable mode (exit code `1`):

```
STATUS | CLOUD | CHECK                     | DETAILS
[FAIL] | aws   | iam-wildcard-policies    | wildcard action/resource granted to richfinance-dev-overprivileged
[FAIL] | aws   | s3-public-access         | richfinance-uploads: public access block missing or disabled; richfinance-public-exports: public access block missing or disabled; richfinance-public-exports: bucket policy allows Principal "*"
[PASS] | aws   | s3-versioning            | richfinance-uploads: versioning enabled
[PASS] | aws   | sqs-dead-letter-queue    | csv-import-queue: dead-letters to arn:aws:sqs:us-east-1:000000000000:csv-import-dlq after 3 receives
[PASS] | aws   | secrets-manager-inventory | richfinance/app-secrets: present
[PASS] | azure | blob-public-access       | richfinance-reports: private (access: none)

4 PASS, 2 FAIL, 0 WARN
```

Machine-readable output for a report or CI gate:

```bash
python scripts/security-audit.py --json
python scripts/security-audit.py --json --no-fail-on-findings   # never exit 1
```

The scanner exits `1` when any check is `FAIL` (`--fail-on-findings`, the
default) and `0` otherwise.

## Phase D — Blue Team remediation

Switch the whole lab back to the hardened profile:

```bash
python scripts/bootstrap-local-cloud.py --mode hardened
```

Declarative equivalent:

```bash
cd infra && tofu apply -var="security_mode=hardened"
```

That deletes the wildcard role (`richfinance-dev-overprivileged`), empties and
deletes `richfinance-public-exports`, re-enables all four public access block
flags on `richfinance-uploads` and leaves versioning, the DLQ redrive policy,
the secret, the SNS topic and the log group in place.

Re-run the audit:

```bash
python scripts/security-audit.py
```

```
STATUS | CLOUD | CHECK                    | DETAILS
[PASS] | aws   | iam-wildcard-policies    | 1 role(s) follow least privilege
[PASS] | aws   | s3-public-access         | 1 bucket(s) block public access
[PASS] | aws   | s3-versioning            | richfinance-uploads: versioning enabled
[PASS] | aws   | sqs-dead-letter-queue    | csv-import-queue: dead-letters to ...:csv-import-dlq after 3 receives
[PASS] | aws   | secrets-manager-inventory | richfinance/app-secrets: present
[PASS] | azure | blob-public-access       | richfinance-reports: private (access: none)

6 PASS, 0 FAIL, 0 WARN
```

Exit code `0`: every control holds. Re-run Phase A whenever you want to break
it again.

## Rules of engagement

- Local floci/floci-az only. Never point the dummy credentials — or the
  vulnerable `security_mode` — at a real AWS or Azure account.
- The `vulnerable` resources are the anti-pattern: wildcard IAM policies, buckets
  without a public access block, anonymous bucket policies. Copy the hardened
  side, never those.
- If a check reports `WARN`, the resource could not be read (floci down, the
  call is not served, or the secret is missing) — it counts as neither a pass
  nor a `FAIL` and never changes the exit code.

## Where things live

| File | Role |
| --- | --- |
| `infra/main.tf`, `infra/variables.tf`, `infra/outputs.tf` | `security_mode` toggle and every resource above |
| `scripts/bootstrap-local-cloud.py` | same resources without OpenTofu, plus the Azure container |
| `scripts/security-audit.py` | the six checks behind the table |
| `backend/tests/test_security_audit.py` | unit tests for each check with fake clients |
