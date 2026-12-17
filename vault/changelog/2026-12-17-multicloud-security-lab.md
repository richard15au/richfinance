---
title: Multi-Cloud IaC & Security Lab (Hardened vs Vulnerable)
tags: [changelog]
---
Spec: [[richfinance-security-lab]]

- `infra/` (OpenTofu): added `secretsmanager`, `sns`, `logs` Floci endpoints; SQS Dead-Letter Queue (`csv-import-dlq`) + redrive policy; S3 versioning & Public Access Block; Secrets Manager secret (`richfinance/app-secrets`); SNS topic (`richfinance-security-alerts`); CloudWatch log group; and `var.security_mode` (`hardened` | `vulnerable`) toggle creating an overprivileged IAM role and public S3 bucket when in `vulnerable` mode.
- `scripts/bootstrap-local-cloud.py`: added `--mode hardened|vulnerable` and idempotent provisioning for all new AWS/Azure resources.
- `scripts/security-audit.py`: local Prowler-style CSPM auditor checking IAM wildcards, S3 public access, S3 versioning, SQS DLQs, Secrets Manager, and Azure Blob (`floci-az`) container public access (`--json` and non-zero exit on FAIL).
- `backend/tests/test_security_audit.py`: unit tests covering PASS and FAIL rules with injected fake clients.
- `docs/SECURITY-LAB.md` & `README.md`: Red Team recon -> CSPM Audit -> Blue Team remediation walkthrough.

Verified: `python3 -m compileall scripts backend` passes.
Not verified: `pytest` and live `security-audit.py` run against Floci (run inside the Ubuntu VM `.venv` where `boto3`/`azure-storage-blob`/Docker are installed).
