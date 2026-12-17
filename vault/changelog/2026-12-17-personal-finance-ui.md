---
title: Refine RichFinance UI into a personal finance tracker
tags: [changelog]
---

- Renamed navigation labels to Overview, Accounts, Transactions, Reports.
- Replaced credit-card `BankCard` visuals with `AccountBalanceCard` (account type badge, currency, balance).
- Updated Overview with Monthly Spend / Monthly Budget / Recurring Bills summary, Recurring Subscriptions list, and CSV Import card.
- Fixed `AnimatedCounter` decimal separator (`$0.00`).
- Replaced right sidebar stacked cards with a compact account balance list and local/synthetic data note.

Verified: `npm --prefix frontend run typecheck` and `npm --prefix frontend run lint` pass.
