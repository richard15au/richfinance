---
title: RichFinance all-local multi-cloud lab
status: ready
tags: [spec]
---

## Goal
Whole stack runs offline in one `docker compose`: Postgres, floci (AWS: S3+SQS), floci-az (Azure Blob), floci-ui, Ollama, Arize Phoenix. App adds CSV ingestion via S3+SQS, monthly report archive to Azure Blob, a LangGraph copilot (LiteLLM to Ollama), an alert engine, local tracing, numeric evals and a financial guardrail. Builds on the merged Phase 1 app.

## Scope
- In: everything in the brief `Update Brief: All-Local Multi-Cloud Lab` (steps 1-5). Remove any remaining cloud dependency (Plaid, Appwrite, Langfuse, cloud keys).
- Out: real data, auth, any non-local service.

## Data changes
New tables via Alembic: `archived_reports` (id,user_id,month,blob_name,container,created_at,summary json), `llm_traces` optional. `transactions.source_s3_key` nullable. Seed extended to 6 months.

## API / UI
- `POST /api/transactions/import-csv` (S3 upload + SQS message; worker consumes, categorizes with rule fallback, inserts, sets source_s3_key)
- `POST /api/reports/generate-monthly`, `GET /api/reports`, `GET /api/reports/{id}/download`
- `POST /api/copilot/chat` (streaming, LangGraph: router, spending analyst with 4 deterministic tools, budget coach)
- `POST /api/alerts/scan`, `GET /api/alerts` (spike >30% vs 3-mo avg, duplicate within 48h, recurring/renewals; snapshot to floci-az)
- UI: floating Copilot widget with starter prompts and guardrail text, alerts panel, reports list with download button.

## Acceptance checks
- [ ] `docker compose config` valid; services and ports as in brief
- [ ] `scripts/bootstrap-local-cloud.py` idempotent; `infra/` OpenTofu config
- [ ] Unit tests with mocked/moto-free fakes for importer, reports, alert rules, tools
- [ ] `backend/evals/run_evals.py` with 10-15 prompts compared to SQL ground truth
- [ ] Frontend typecheck, lint, build pass
- [ ] README one-command startup; `backend/.env.example` local-only

## Tasks (orchestrator ticks these off as it goes)
- [ ] Implementation with tests
- [ ] Review and checks
- [ ] Changelog note
- [ ] PR opened
