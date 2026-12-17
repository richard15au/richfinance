# RichFinance — all-local multi-cloud lab

Personal-finance demo that runs entirely on your machine: Postgres, fake AWS
(S3, SQS, IAM, Lambda, EventBridge) on **floci**, fake Azure Blob on
**floci-az**, a browser for both at **floci-ui**, a local LLM on **Ollama** and
local traces in **Arize Phoenix**.
No cloud accounts, no API keys, no Plaid/Appwrite/Langfuse.

## 1. Start the stack

```bash
docker compose up -d
```

| Service | Port(s) | What it is |
| --- | --- | --- |
| `postgres` | 5432 | Postgres 16, db `richfinance` |
| `floci` | 4566 | local AWS (S3, SQS, IAM, Lambda, EventBridge) |
| `floci-az` | 4577 | local Azure Blob |
| `floci-ui` | 4500 | web UI for floci + floci-az |
| `ollama` | 11434 | local LLM runtime |
| `phoenix` | 6006 (UI), 4317 (OTLP gRPC) | trace collector + viewer |

## 2. Pull the model

```bash
docker compose exec ollama ollama pull qwen2.5:3b
```

## 3. Create the local cloud resources

Idempotent — safe to re-run:

```bash
python scripts/bootstrap-local-cloud.py
```

It creates the Azure Blob container `richfinance-reports` (on floci-az) and the
local AWS lab on floci: the S3 bucket `richfinance-uploads`, the SQS queue
`csv-import-queue`, the IAM role `richfinance-lambda-role` with its
least-privilege policy, the S3 -> SQS notification for `imports/*.csv`, the
Lambda `richfinance-monthly-audit` and the EventBridge rule
`richfinance-daily-audit` (`rate(1 day)`) that invokes it. Every step prints
`created` or `already existed`; a service floci does not serve is reported as a
warning instead of failing the bootstrap. It needs `boto3` and
`azure-storage-blob` (both in `backend/requirements.txt`) and reads its settings
from the environment with local defaults, so no arguments are required.

The AWS side can be managed with OpenTofu/Terraform instead — see
[`infra/README.md`](infra/README.md), or run it directly:

```bash
cd infra && tofu init && tofu apply
```

### Security lab (hardened vs vulnerable)

Both the bootstrap and OpenTofu take a `security_mode`: `hardened` (default) keeps
the four S3 public access block flags on and leaves the lab clean; `vulnerable`
adds an intentionally over-privileged IAM role (`richfinance-dev-overprivileged`)
and a world-readable bucket (`richfinance-public-exports`) for authorised local
pentest practice.

```bash
python scripts/bootstrap-local-cloud.py --mode vulnerable   # or: tofu apply -var="security_mode=vulnerable"
python scripts/security-audit.py                            # PASS/FAIL table, exit 1 on findings
python scripts/bootstrap-local-cloud.py --mode hardened     # remediate, then re-audit
```

The full Red Team -> audit -> Blue Team walkthrough is in
[`docs/SECURITY-LAB.md`](docs/SECURITY-LAB.md).

### Inspect the lab with the AWS CLI

The CLI works against floci with the dummy `lokal`/`lokal` credentials:

```bash
export AWS_ACCESS_KEY_ID=lokal AWS_SECRET_ACCESS_KEY=lokal AWS_DEFAULT_REGION=us-east-1

aws --endpoint-url=http://localhost:4566 iam list-roles
aws --endpoint-url=http://localhost:4566 s3api get-bucket-notification-configuration --bucket richfinance-uploads
aws --endpoint-url=http://localhost:4566 sqs get-queue-attributes --queue-url http://localhost:4566/000000000000/csv-import-queue --attribute-names Policy
aws --endpoint-url=http://localhost:4566 lambda invoke --function-name richfinance-monthly-audit /tmp/audit.json
aws --endpoint-url=http://localhost:4566 events list-rules
```

`lambda invoke` runs the daily audit by hand: it calls `POST /api/alerts/scan`
and `POST /api/reports/generate-monthly` on the backend (`RICHFINANCE_API_URL`,
default `http://host.docker.internal:8000`) and writes the summary to
`/tmp/audit.json`. Every resource is also visible in floci-ui at
<http://localhost:4500>.

## 4. Backend

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp env.example.txt .env           # local-only values, edit if you need to
alembic upgrade head
python -m app.seed                # idempotent synthetic data, demo user "demo"
uvicorn app.main:app --reload     # http://localhost:8000
```

In a second shell, start the CSV import worker:

```bash
cd backend && source .venv/bin/activate
python -m app.worker
```

## 5. Frontend

```bash
cd frontend
npm install
npm run dev                       # http://localhost:3000
```

The UI reads `NEXT_PUBLIC_API_URL`, which defaults to `http://localhost:8000`.

## Local UIs

- **floci-ui** — <http://localhost:4500>: browse the fake S3 bucket, SQS queues
  and Azure Blob containers.
- **Phoenix** — <http://localhost:6006>: inspect copilot traces sent to
  `http://localhost:4317`.

## Guardrail

The Copilot is informational only: it answers questions about your own
transactions, budgets and alerts, and shows this text in the widget:

> Informational only — not financial advice. I only read your local synthetic
> data; I cannot move money or give investment, tax or legal advice.

Requests that step outside that are refused rather than answered.

## Tests

```bash
cd backend && pytest
cd frontend && npm run typecheck && npm run lint
```
