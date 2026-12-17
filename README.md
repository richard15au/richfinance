# RichFinance — all-local multi-cloud lab

Personal-finance demo that runs entirely on your machine: Postgres, fake AWS
(S3 + SQS) on **floci**, fake Azure Blob on **floci-az**, a browser for both at
**floci-ui**, a local LLM on **Ollama** and local traces in **Arize Phoenix**.
No cloud accounts, no API keys, no Plaid/Appwrite/Langfuse.

## 1. Start the stack

```bash
docker compose up -d
```

| Service | Port(s) | What it is |
| --- | --- | --- |
| `postgres` | 5432 | Postgres 16, db `richfinance` |
| `floci` | 4566 | local AWS (S3, SQS) |
| `floci-az` | 4577 | local Azure Blob |
| `floci-ui` | 4500 | web UI for floci + floci-az |
| `ollama` | 11434 | local LLM runtime |
| `phoenix` | 6006 (UI), 4317 (OTLP gRPC) | trace collector + viewer |

## 2. Pull the model

```bash
docker compose exec ollama ollama pull qwen2.5:3b
```

## 3. Create the local buckets and queue

Idempotent — safe to re-run:

```bash
python scripts/bootstrap-local-cloud.py
```

It creates the S3 bucket `richfinance-uploads`, the SQS queue
`csv-import-queue` (both on floci) and the Azure Blob container
`richfinance-reports` (on floci-az), printing `created` or `already existed`
for each. It needs `boto3` and `azure-storage-blob` (both in
`backend/requirements.txt`) and reads its settings from the environment with
local defaults, so no arguments are required.

The AWS side can be managed with OpenTofu/Terraform instead — see
[`infra/README.md`](infra/README.md).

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
