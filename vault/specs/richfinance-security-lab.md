---
title: RichFinance Multi-Cloud IaC & Security Lab (Hardened vs Vulnerable)
status: ready
tags: [spec]
---

## Goal
Turn the local Floci + Floci-AZ stack into a real-world multi-cloud IaC and cloud security lab with production AWS/Azure patterns (SQS DLQ, S3 versioning, Secrets Manager, SNS alerts, CloudWatch logs), a `hardened` vs `vulnerable` OpenTofu/bootstrap toggle, an automated Prowler-style local CSPM audit script, and a Red/Blue lab guide.

## Scope
- In:
  - `infra/`: add `secretsmanager`, `sns`, `logs` endpoints to `aws` provider; add SQS Dead-Letter Queue (`csv-import-dlq`) + redrive policy, S3 bucket versioning, Secrets Manager secret (`richfinance/app-secrets`), SNS topic (`richfinance-security-alerts`), CloudWatch log group (`/aws/lambda/richfinance-monthly-audit`), and `var.security_mode` (`"hardened"` default | `"vulnerable"`).
    - In `hardened` mode: S3 public access block enabled, least-privilege IAM policy.
    - In `vulnerable` mode: creates an intentionally misconfigured `aws_iam_policy` with wildcard `*` actions/resources attached to a lab user/role (`richfinance-dev-overprivileged`) and a public-read S3 bucket (`richfinance-public-exports`) for authorized local pentest practice.
  - `scripts/bootstrap-local-cloud.py`: add `--mode hardened|vulnerable` CLI flag (default `hardened`); idempotently provision DLQ + redrive, S3 versioning, Secrets Manager secret, SNS topic, CloudWatch log group, plus vulnerable lab resources only when `--mode vulnerable`.
  - `scripts/security-audit.py`: local AWS (`floci`) + Azure (`floci-az`) security posture scanner (Prowler-style) checking: IAM wildcard policies, S3 public buckets / missing public access block, S3 versioning disabled, SQS missing DLQ, Secrets Manager inventory, and Azure Blob container public access (`richfinance-reports`). Outputs PASS/FAIL table, JSON option (`--json`), non-zero exit on FAIL.
  - `docs/SECURITY-LAB.md`: Red Team vs Blue Team hands-on exercises against local Floci + Floci-AZ (AWS CLI recon, exploiting `vulnerable` mode, running `security-audit.py`, remediating to `hardened` mode, re-auditing to 100% PASS).
  - `backend/tests/test_security_audit.py`: unit tests for `scripts/security-audit.py` rules using fake boto3/azure clients (no Docker needed).
- Out: real cloud credentials, external network calls, frontend changes.

## Acceptance checks
- [ ] `python3 -m compileall scripts backend` passes
- [ ] `infra/main.tf` supports `security_mode` (`hardened` | `vulnerable`) and adds DLQ, S3 versioning, Secrets Manager, SNS, CloudWatch Logs
- [ ] `scripts/security-audit.py` runs cleanly with `--help` and has unit tests covering PASS and FAIL findings
- [ ] `docs/SECURITY-LAB.md` documents the Red Team -> Audit -> Blue Team workflow

## Tasks (orchestrator ticks these off as it goes)
- [x] Implementation with tests
- [x] Review and checks
- [x] Changelog note
- [x] PR opened
