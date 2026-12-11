---
title: RichFinance Phase 1 - Base setup and synthetic bank data
status: ready
tags: [spec]
---

## Goal
A local RichFinance dashboard (rebranded fork of adrianhajdin/banking) shows accounts, transactions, category charts and budgets served by a FastAPI + PostgreSQL backend seeded with synthetic data. Runs at $0, no Plaid/Appwrite.

## Scope
- In: `frontend/` fork + rebrand; `backend/` FastAPI, SQLAlchemy (async) + Alembic, Docker Postgres; seed script; read endpoints; dashboard wired to them.
- Out: CSV import (Phase 2), copilot/LangGraph (Phase 3), alert scan (Phase 4), Langfuse/evals (Phase 5). No real bank data. No auth beyond a fixed demo `user_id`.

## Data changes
Tables: `accounts`, `transactions`, `budgets`, `alerts`, `chat_sessions`, `chat_messages` (columns per project brief section 3). One Alembic initial migration.

## API / UI
- `GET /api/accounts`, `GET /api/transactions?account_id&start&end&category`, `GET /api/spending/by-category?start&end`, `GET /api/budgets?month`.
- Frontend dashboard pages call these; Plaid/Appwrite code removed or stubbed.
- Config via `backend/.env` (gitignored) and `backend/.env.example` with the brief's variables.

## Acceptance checks
- [ ] `docker compose up -d db` + `alembic upgrade head` + `python -m app.seed` succeeds
- [ ] Seed gives 3-6 months of checking/savings/credit data incl. rent, groceries, dining, utilities, streaming, 2 duplicate charges, 1+ spending spike
- [ ] pytest covers each endpoint against seeded data
- [ ] Frontend builds (`npm run build`) and dashboard renders backend data
- [ ] No secrets committed; `.env.example` present

## Files likely involved
`docker-compose.yml`, `backend/app/{main,db,models,seed}.py`, `backend/app/routers/*`, `backend/alembic/`, `backend/tests/`, `frontend/**`.

## Tasks (orchestrator ticks these off as it goes)
- [ ] Implementation with tests
- [ ] Review and checks
- [ ] Changelog note
- [ ] PR opened
