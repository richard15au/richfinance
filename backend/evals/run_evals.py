"""Numeric evals for the copilot: every dollar figure an answer quotes must be in SQL.

Run from ``backend/`` against a seeded database::

    python evals/run_evals.py            # local Ollama model
    python evals/run_evals.py --offline  # stub model, no Ollama needed

Each prompt goes through the real graph and the expected figures come from raw
SQL over the same tables. Exits non-zero when an answer quotes an unsupported
figure (or quotes none at all).
"""

import argparse
import asyncio
import re
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app.copilot import graph  # noqa: E402
from app.db import SessionLocal, engine  # noqa: E402
from app.seed import DEMO_USER_ID  # noqa: E402

TOLERANCE = 0.01
MONEY = re.compile(r"(-?)\$\s?([0-9][0-9,]*(?:\.[0-9]{1,2})?)")
FACTS_MARKER = "Verified tool results:"
DEBIT_SCOPE = """
    FROM transactions t
    JOIN accounts a ON a.id = t.account_id
    WHERE a.user_id = :user_id AND t.tx_type = 'debit'
"""


def dollar_amounts(answer: str) -> list[float]:
    """Every dollar figure in an answer, signs included."""
    amounts = []
    for sign, digits in MONEY.findall(answer):
        value = float(digits.replace(",", ""))
        amounts.append(-value if sign else value)
    return amounts


def _month_start(day: date, offset: int = 0) -> date:
    """First day of the month ``offset`` months away from ``day``'s month."""
    index = day.year * 12 + day.month - 1 + offset
    year, month = divmod(index, 12)
    return date(year, month + 1, 1)


def _month_end(day: date) -> date:
    return _month_start(day, 1) - timedelta(days=1)


def _this_month() -> tuple[date, date]:
    return _month_start(date.today()), date.today()


def _last_month() -> tuple[date, date]:
    start = _month_start(date.today(), -1)
    return start, _month_end(start)


async def _one(session: AsyncSession, sql: str, **params: object) -> float:
    value = (await session.execute(text(sql), {"user_id": DEMO_USER_ID, **params})).scalar()
    return round(float(value or 0), 2)


async def _many(session: AsyncSession, sql: str, **params: object) -> set[float]:
    values = (await session.execute(text(sql), {"user_id": DEMO_USER_ID, **params})).scalars()
    return {round(float(value or 0), 2) for value in values}


async def category_figures(session: AsyncSession, period: tuple[date, date]) -> set[float]:
    """Per-category debit totals of a period and their overall total."""
    window = " AND t.date BETWEEN :start AND :end"
    params = {"start": period[0], "end": period[1]}
    per_category = await _many(
        session, f"SELECT SUM(t.amount) {DEBIT_SCOPE}{window} GROUP BY t.category", **params
    )
    total = await _one(session, f"SELECT SUM(t.amount) {DEBIT_SCOPE}{window}", **params)
    return per_category | {total}


async def period_total(
    session: AsyncSession, period: tuple[date, date], category: str | None
) -> float:
    sql = f"SELECT SUM(t.amount) {DEBIT_SCOPE} AND t.date BETWEEN :start AND :end"
    params: dict[str, object] = {"start": period[0], "end": period[1]}
    if category is not None:
        sql += " AND t.category = :category"
        params["category"] = category
    return await _one(session, sql, **params)


async def compare_figures(
    session: AsyncSession,
    category: str | None,
    period_a: tuple[date, date],
    period_b: tuple[date, date],
) -> set[float]:
    """Both period totals of a category plus their difference."""
    total_a = await period_total(session, period_a, category)
    total_b = await period_total(session, period_b, category)
    return {total_a, total_b, round(total_a - total_b, 2)}


async def recurring_figures(session: AsyncSession) -> set[float]:
    """Average charge per recurring merchant plus the monthly total."""
    averages = await _many(
        session,
        f"SELECT AVG(t.amount) {DEBIT_SCOPE} AND t.is_recurring GROUP BY t.merchant, t.category",
    )
    return averages | {round(sum(averages), 2)}


async def cashflow_figures(session: AsyncSession, months: int) -> set[float]:
    """Income, spending and net per month, their totals and the average monthly net."""
    today = date.today()
    rows = (
        await session.execute(
            text(
                """
                SELECT EXTRACT(YEAR FROM t.date), EXTRACT(MONTH FROM t.date),
                       SUM(CASE WHEN t.tx_type = 'credit' THEN t.amount ELSE 0 END),
                       SUM(CASE WHEN t.tx_type = 'debit' THEN t.amount ELSE 0 END)
                FROM transactions t
                JOIN accounts a ON a.id = t.account_id
                WHERE a.user_id = :user_id AND t.date BETWEEN :start AND :end
                GROUP BY 1, 2
                """
            ),
            {"user_id": DEMO_USER_ID, "start": _month_start(today, -(months - 1)), "end": today},
        )
    ).all()
    by_month = {
        f"{int(year):04d}-{int(month):02d}": (Decimal(income), Decimal(spending))
        for year, month, income, spending in rows
    }
    figures: set[float] = set()
    income_total = spending_total = Decimal("0")
    for offset in range(-(months - 1), 1):
        income, spending = by_month.get(
            _month_start(today, offset).strftime("%Y-%m"), (Decimal("0"), Decimal("0"))
        )
        income_total += income
        spending_total += spending
        figures |= {
            round(float(income), 2),
            round(float(spending), 2),
            round(float(income - spending), 2),
        }
    net = income_total - spending_total
    figures |= {
        round(float(income_total), 2),
        round(float(spending_total), 2),
        round(float(net), 2),
        round(float(net / months), 2),
    }
    return figures


async def _this_month_categories(session: AsyncSession) -> set[float]:
    return await category_figures(session, _this_month())


async def _last_month_categories(session: AsyncSession) -> set[float]:
    return await category_figures(session, _last_month())


async def _dining_compare(session: AsyncSession) -> set[float]:
    return await compare_figures(session, "Dining", _this_month(), _last_month())


async def _groceries_compare(session: AsyncSession) -> set[float]:
    return await compare_figures(session, "Groceries", _this_month(), _last_month())


async def _all_compare(session: AsyncSession) -> set[float]:
    return await compare_figures(session, None, _this_month(), _last_month())


async def _recurring(session: AsyncSession) -> set[float]:
    return await recurring_figures(session)


async def _cashflow_six(session: AsyncSession) -> set[float]:
    return await cashflow_figures(session, 6)


async def _cashflow_three(session: AsyncSession) -> set[float]:
    return await cashflow_figures(session, 3)


async def _budget(session: AsyncSession) -> set[float]:
    """Budget questions use this month's categories and the six-month cashflow."""
    categories = await category_figures(session, _this_month())
    return categories | await cashflow_figures(session, 6)


@dataclass(frozen=True)
class EvalCase:
    prompt: str
    figures: Callable[[AsyncSession], Awaitable[set[float]]]


CASES: tuple[EvalCase, ...] = (
    EvalCase("Where did my money go this month?", _this_month_categories),
    EvalCase("How much did I spend by category last month?", _last_month_categories),
    EvalCase("Compare my dining spend this month vs last month", _dining_compare),
    EvalCase("Compare my dining spending versus the previous month", _dining_compare),
    EvalCase("Compare my groceries spend this month vs last month", _groceries_compare),
    EvalCase("Compare my spending this month vs last month", _all_compare),
    EvalCase("List my recurring subscriptions", _recurring),
    EvalCase("What subscriptions am I paying for?", _recurring),
    EvalCase("What is my cashflow over the last 6 months?", _cashflow_six),
    EvalCase("What are my income and spending over the last 3 months?", _cashflow_three),
    EvalCase("Where can I save money each month?", _budget),
    EvalCase("Am I over budget this month?", _budget),
)


class OfflineLLM:
    """Stub model: routing errors out to the keyword fallbacks, the answer is the facts."""

    async def complete(self, messages: list[dict[str, str]]) -> str:
        raise RuntimeError("offline stub has no model")

    async def stream(self, messages: list[dict[str, str]]) -> AsyncIterator[str]:
        yield messages[-1]["content"].split(FACTS_MARKER, 1)[-1]


async def run(offline: bool) -> int:
    """Check every case; returns the number of prompts that failed."""
    llm = OfflineLLM() if offline else graph.DEFAULT_LLM
    failures = 0
    print(f"{'prompt':<62} {'figures':>7}  result")
    print("-" * 92)
    try:
        async with SessionLocal() as session:
            for case in CASES:
                state = await graph.run_copilot(session, case.prompt, llm=llm)
                quoted = dollar_amounts(state["answer"])
                expected = await case.figures(session)
                unsupported = [
                    amount
                    for amount in quoted
                    if not any(abs(amount - figure) <= TOLERANCE for figure in expected)
                ]
                if not quoted:
                    detail = "FAIL: no dollar figures in the answer"
                elif unsupported:
                    detail = "FAIL: not in SQL: " + ", ".join(
                        f"${amount:,.2f}" for amount in unsupported
                    )
                else:
                    detail = "ok"
                failures += 0 if detail == "ok" else 1
                print(f"{case.prompt[:62]:<62} {len(quoted):>7}  {detail}")
    finally:
        await engine.dispose()
    print("-" * 92)
    print(f"{len(CASES) - failures}/{len(CASES)} prompts matched the SQL ground truth")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Copilot numeric evals against SQL ground truth")
    parser.add_argument(
        "--offline", action="store_true", help="use a stub model instead of Ollama"
    )
    args = parser.parse_args()
    return 1 if asyncio.run(run(args.offline)) else 0


if __name__ == "__main__":
    sys.exit(main())
