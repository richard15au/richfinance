# RichFinance (frontend)

A personal finance dashboard built with Next.js 14 and TypeScript. RichFinance
shows account balances, transactions, spending per category and monthly budgets
for a fixed demo user — no sign-in, bank linking or money movement.

The app talks to the RichFinance backend API (FastAPI, see `../backend`) instead
of Plaid, Dwolla or Appwrite.

## Tech stack

- [Next.js](https://nextjs.org/) 14 (App Router, server components)
- TypeScript
- TailwindCSS + shadcn/ui primitives (Radix)
- Chart.js / react-chartjs-2

## Features

- **Dashboard** (`/`): total balance, account cards, recent transactions,
  spending-by-category doughnut chart and monthly budgets (spent vs limit).
- **My Accounts** (`/my-banks`): every tracked account as a card.
- **Transaction History** (`/transaction-history`): account switcher, account
  balance and a paginated transaction table.
- **Demo user**: RichFinance renders a fixed demo user (`DEMO_USER` in
  `constants/index.ts`). `/sign-in`, `/sign-up` and `/payment-transfer`
  redirect to `/`.

## Quick start

Prerequisites: Node.js 18+ and npm, plus the RichFinance backend running on
`http://localhost:8000`.

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

### Environment variables

| Variable | Default | Description |
| --- | --- | --- |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | Base URL of the RichFinance backend API. |

## Scripts

| Script | What it does |
| --- | --- |
| `npm run dev` | Start the development server. |
| `npm run build` | Production build. |
| `npm run start` | Serve the production build. |
| `npm run lint` | ESLint (`next lint`). |
| `npm run typecheck` | TypeScript type checking (`tsc --noEmit`). |

## API

All data is fetched from the backend in `lib/api.ts`:

| Endpoint | Query parameters | Response |
| --- | --- | --- |
| `GET /api/accounts` | – | `[{ id, name, account_type, currency, balance }]` |
| `GET /api/transactions` | `account_id`, `start`, `end`, `category` | `[{ id, account_id, date, merchant, category, amount, tx_type, is_recurring }]` |
| `GET /api/spending/by-category` | `start`, `end` | `[{ category, total }]` |
| `GET /api/budgets` | `month` | `[{ category, monthly_limit, month }]` |

Amounts are plain numbers; `start`, `end` and `month` are ISO dates
(`YYYY-MM-DD`, `YYYY-MM`).

## Project structure

```
app/
  (root)/            dashboard, my-banks and transaction-history pages
  (auth)/            sign-in/sign-up redirects
  layout.tsx         root layout and metadata
components/          dashboard widgets, transaction table and UI primitives
constants/           navigation links, demo user, category styles
lib/api.ts           typed fetch helpers for the backend API
lib/utils.ts         formatting and URL helpers
types/index.d.ts     shared API and component types
```
