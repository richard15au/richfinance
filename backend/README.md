# RichFinance backend

FastAPI + PostgreSQL (async SQLAlchemy 2, Alembic) serving synthetic bank data.

## Setup

```bash
docker compose up -d db          # postgres:16 on localhost:5432, db "richfinance"
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env             # then edit if you need to
alembic upgrade head
python -m app.seed               # idempotent, deterministic (seed 1337), demo user "demo"
uvicorn app.main:app --reload
```

`.env` / `.env.example` variables:

```
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/richfinance
LLM_MODEL=ollama/qwen2.5:7b
OLLAMA_API_BASE=http://localhost:11434
GEMINI_API_KEY=
OPENAI_API_KEY=
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
LANGFUSE_HOST=https://cloud.langfuse.com
```

## Endpoints

| Endpoint | Notes |
| --- | --- |
| `GET /health` | DB ping |
| `GET /api/accounts` | checking / savings / credit |
| `GET /api/transactions?account_id&start&end&category` | newest first |
| `GET /api/spending/by-category?start&end` | SQL `SUM` of debits only |
| `GET /api/budgets?month` | `YYYY-MM`, defaults to the current month |

CORS allows `http://localhost:3000`.

## Tests

```bash
cd backend && pytest
```

Tests drop, migrate and seed a throwaway `richfinance_test` database (override with
`TEST_DATABASE_URL`; the name must end in `_test`). Postgres must be running.
