---
title: RichFinance all-local multi-cloud lab
tags: [changelog]
---
Spec: [[richfinance-local-lab]]

- `docker-compose.yml`: postgres, floci (:4566), floci-az (:4577), floci-ui (:4500), ollama (:11434), phoenix (:6006).
- `scripts/bootstrap-local-cloud.py` and `infra/` (OpenTofu): S3 bucket, SQS queue, Azure Blob container.
- Backend: S3+SQS CSV import and worker, categorizer, Azure-archived monthly reports, LangGraph copilot (LiteLLM to Ollama, deterministic SQL tools), alert engine with audit snapshots, Phoenix tracing, numeric evals, 6-month seed.
- Frontend: Copilot widget with guardrail text, alerts panel, reports page, CSV import card. Plaid/Appwrite/Sentry code and env removed.

Verified: backend `compileall`; frontend typecheck, lint and build.
Not verified: pytest, migrations, seed, docker compose up, evals (no Docker permission in the build environment). Evals support `--offline` with a stub LLM.
