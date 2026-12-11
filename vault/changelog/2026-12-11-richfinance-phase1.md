---
title: RichFinance Phase 1 - base setup
tags: [changelog]
---
Spec: [[richfinance-phase1]]

- `backend/`: FastAPI, async SQLAlchemy, Alembic initial migration, synthetic seed, read endpoints, pytest suite.
- `frontend/`: adrianhajdin/banking rebranded to RichFinance; Plaid/Dwolla/Appwrite/Sentry removed; dashboard wired to the API via `lib/api.ts`.
- `docker-compose.yml`: Postgres 16.

Verified: frontend typecheck, lint and build pass.
Not verified: backend pytest, migration and seed were never run (no Docker permission or local Postgres in the build environment).
Leftover: `/api/sentry-example-api` route still present in the frontend.
