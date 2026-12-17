"""Deterministic SQL tools the copilot answers from.

The LLM never computes a number: the graph picks a tool, this module turns the
question into arguments and returns plain SQL aggregates as JSON-ready floats.
"""

import re
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import tracing
from app.categorizer import CATEGORIES
from app.models import Account, Transaction
from app.seed import DEMO_USER_ID

DEFAULT_CASHFLOW_MONTHS = 6
MAX_CASHFLOW_MONTHS = 24

# Phrases that pick a tool when the LLM's tool choice is unusable.
TOOL_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("get_recurring_subscriptions", ("recurring", "subscription")),
    ("compare_periods", ("compare", "versus", " vs ", "change")),
    ("get_cashflow_summary", ("cash flow", "cashflow", "income", "save", "saving")),
)

EXPLICIT_MONTH = re.compile(r"\b(\d{4})-(\d{2})\b")
MONTH_COUNT = re.compile(r"\b(\d{1,2})\s+month")


def _month_start(day: date, offset: int = 0) -> date:
    """First day of the month ``offset`` months away from ``day``'s month."""
    index = day.year * 12 + day.month - 1 + offset
    year, month = divmod(index, 12)
    return date(year, month + 1, 1)


def _month_end(day: date) -> date:
    return _month_start(day, 1) - timedelta(days=1)


def _money(value: Decimal | None) -> float:
    """SQL decimal to a float rounded to cents."""
    return round(float(value), 2) if value is not None else 0.0


async def get_spending_by_category(
    session: AsyncSession, start_date: date, end_date: date
) -> dict:
    """Debit spend per category between ``start_date`` and ``end_date``, largest first."""
    rows = (
        await session.execute(
            select(Transaction.category, func.sum(Transaction.amount))
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Account.user_id == DEMO_USER_ID,
                Transaction.tx_type == "debit",
                Transaction.date >= start_date,
                Transaction.date <= end_date,
            )
            .group_by(Transaction.category)
            .order_by(func.sum(Transaction.amount).desc())
        )
    ).all()
    total = sum((amount for _, amount in rows), Decimal("0"))
    return {
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "total": _money(total),
        "categories": [
            {"category": category, "total": _money(amount)} for category, amount in rows
        ],
    }


async def _debit_total(
    session: AsyncSession, start_date: date, end_date: date, category: str | None
) -> Decimal:
    stmt = (
        select(func.sum(Transaction.amount))
        .join(Account, Account.id == Transaction.account_id)
        .where(
            Account.user_id == DEMO_USER_ID,
            Transaction.tx_type == "debit",
            Transaction.date >= start_date,
            Transaction.date <= end_date,
        )
    )
    if category is not None:
        stmt = stmt.where(Transaction.category == category)
    total = (await session.execute(stmt)).scalar()
    return Decimal(total) if total is not None else Decimal("0")


async def compare_periods(
    session: AsyncSession,
    period_a: tuple[date, date],
    period_b: tuple[date, date],
    category: str | None = None,
) -> dict:
    """Spend in ``period_a`` against ``period_b``, for one category or all of them."""
    total_a = await _debit_total(session, *period_a, category)
    total_b = await _debit_total(session, *period_b, category)
    change = total_a - total_b
    return {
        "category": category or "All categories",
        "period_a": {
            "start_date": period_a[0].isoformat(),
            "end_date": period_a[1].isoformat(),
            "total": _money(total_a),
        },
        "period_b": {
            "start_date": period_b[0].isoformat(),
            "end_date": period_b[1].isoformat(),
            "total": _money(total_b),
        },
        "change": _money(change),
        "change_pct": round(float(change / total_b * 100), 1) if total_b else None,
    }


async def get_recurring_subscriptions(session: AsyncSession) -> dict:
    """Recurring charges per merchant with their average charge."""
    rows = (
        await session.execute(
            select(
                Transaction.merchant,
                Transaction.category,
                func.avg(Transaction.amount),
                func.max(Transaction.date),
                func.count(Transaction.id),
            )
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Account.user_id == DEMO_USER_ID,
                Transaction.tx_type == "debit",
                Transaction.is_recurring.is_(True),
            )
            .group_by(Transaction.merchant, Transaction.category)
            .order_by(func.avg(Transaction.amount).desc())
        )
    ).all()
    subscriptions = [
        {
            "merchant": merchant,
            "category": category,
            "monthly_amount": _money(average),
            "last_charged": last_charged.isoformat(),
            "charges": count,
        }
        for merchant, category, average, last_charged, count in rows
    ]
    return {
        "count": len(subscriptions),
        "monthly_total": round(sum(row["monthly_amount"] for row in subscriptions), 2),
        "subscriptions": subscriptions,
    }


async def get_cashflow_summary(
    session: AsyncSession, months: int = DEFAULT_CASHFLOW_MONTHS
) -> dict:
    """Income against spending per month for the trailing ``months`` months."""
    months = max(1, min(months, MAX_CASHFLOW_MONTHS))
    today = date.today()
    start = _month_start(today, -(months - 1))
    year = extract("year", Transaction.date)
    month = extract("month", Transaction.date)
    rows = (
        await session.execute(
            select(year, month, Transaction.tx_type, func.sum(Transaction.amount))
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Account.user_id == DEMO_USER_ID,
                Transaction.date >= start,
                Transaction.date <= today,
            )
            .group_by(year, month, Transaction.tx_type)
        )
    ).all()

    totals: dict[str, dict[str, Decimal]] = {}
    for year_value, month_value, tx_type, total in rows:
        key = f"{int(year_value):04d}-{int(month_value):02d}"
        bucket = totals.setdefault(key, {"income": Decimal("0"), "spending": Decimal("0")})
        bucket["income" if tx_type == "credit" else "spending"] += Decimal(total)

    monthly = []
    income = spending = Decimal("0")
    for offset in range(-(months - 1), 1):
        key = _month_start(today, offset).strftime("%Y-%m")
        bucket = totals.get(key, {"income": Decimal("0"), "spending": Decimal("0")})
        income += bucket["income"]
        spending += bucket["spending"]
        monthly.append(
            {
                "month": key,
                "income": _money(bucket["income"]),
                "spending": _money(bucket["spending"]),
                "net": _money(bucket["income"] - bucket["spending"]),
            }
        )
    net = income - spending
    return {
        "months": months,
        "start_date": start.isoformat(),
        "end_date": today.isoformat(),
        "income": _money(income),
        "spending": _money(spending),
        "net": _money(net),
        "average_monthly_net": _money(net / months),
        "monthly": monthly,
    }


def keyword_tool(message: str) -> str:
    """Deterministic tool choice for when the LLM does not answer usably."""
    text = f" {message.lower()} "
    for name, needles in TOOL_KEYWORDS:
        if any(needle in text for needle in needles):
            return name
    return "get_spending_by_category"


def _period(message: str, today: date) -> tuple[date, date]:
    """The month a question asks about: explicit YYYY-MM, this month or last month."""
    text = message.lower()
    start = _month_start(today, -1 if "last month" in text and "this month" not in text else 0)
    match = EXPLICIT_MONTH.search(text)
    if match and 1 <= int(match.group(2)) <= 12:
        start = date(int(match.group(1)), int(match.group(2)), 1)
    return start, (today if start == _month_start(today) else _month_end(start))


def _category(message: str) -> str | None:
    """The first known category named in the question, if any."""
    text = message.lower()
    return next((c for c in CATEGORIES if re.search(rf"\b{c.lower()}\b", text)), None)


def tool_arguments(name: str, message: str, today: date | None = None) -> dict:
    """Parse the arguments of tool ``name`` out of a natural-language question."""
    today = today or date.today()
    if name == "compare_periods":
        period_a = _period(message, today)
        previous = _month_start(period_a[0], -1)
        return {
            "period_a": period_a,
            "period_b": (previous, _month_end(previous)),
            "category": _category(message),
        }
    if name == "get_cashflow_summary":
        match = MONTH_COUNT.search(message.lower())
        return {"months": int(match.group(1)) if match else DEFAULT_CASHFLOW_MONTHS}
    if name == "get_spending_by_category":
        start, end = _period(message, today)
        return {"start_date": start, "end_date": end}
    return {}


TOOLS = {
    "get_spending_by_category": get_spending_by_category,
    "compare_periods": compare_periods,
    "get_recurring_subscriptions": get_recurring_subscriptions,
    "get_cashflow_summary": get_cashflow_summary,
}
TOOL_NAMES = tuple(TOOLS)


async def call_tool(
    name: str, session: AsyncSession, message: str, today: date | None = None
) -> dict:
    """Run tool ``name`` with arguments parsed from ``message``; returns the result + name."""
    if name not in TOOLS:
        raise ValueError(f"unknown copilot tool: {name}")
    arguments = tool_arguments(name, message, today)
    async with tracing.span(f"copilot.tool.{name}", tool=name, **arguments):
        return {"tool": name, "result": await TOOLS[name](session, **arguments)}
