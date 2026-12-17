"""Copilot tools answer with SQL-exact numbers over the seeded demo data."""

from collections import defaultdict
from collections.abc import AsyncIterator
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.copilot import tools
from app.db import SessionLocal
from app.models import Account, Transaction
from app.seed import DEMO_USER_ID


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as db:
        yield db


def _month_start(day: date, offset: int = 0) -> date:
    index = day.year * 12 + day.month - 1 + offset
    year, month = divmod(index, 12)
    return date(year, month + 1, 1)


def _this_month() -> tuple[date, date]:
    return _month_start(date.today()), date.today()


def _last_month() -> tuple[date, date]:
    start = _month_start(date.today(), -1)
    return start, _month_start(date.today()) - timedelta(days=1)


async def _debits(session: AsyncSession, start: date, end: date) -> list[Transaction]:
    return list(
        (
            await session.scalars(
                select(Transaction)
                .join(Account, Account.id == Transaction.account_id)
                .where(
                    Account.user_id == DEMO_USER_ID,
                    Transaction.tx_type == "debit",
                    Transaction.date >= start,
                    Transaction.date <= end,
                )
            )
        ).all()
    )


async def test_spending_by_category_matches_the_transactions(session):
    start, end = _this_month()
    expected: defaultdict[str, float] = defaultdict(float)
    for transaction in await _debits(session, start, end):
        expected[transaction.category] += float(transaction.amount)

    result = await tools.get_spending_by_category(session, start, end)

    assert result["start_date"] == start.isoformat()
    assert result["end_date"] == end.isoformat()
    assert {row["category"]: row["total"] for row in result["categories"]} == {
        category: round(total, 2) for category, total in expected.items()
    }
    assert result["total"] == round(sum(expected.values()), 2)
    totals = [row["total"] for row in result["categories"]]
    assert totals == sorted(totals, reverse=True)


async def test_spending_by_category_without_transactions(session):
    result = await tools.get_spending_by_category(session, date(1999, 1, 1), date(1999, 1, 31))

    assert result == {
        "start_date": "1999-01-01",
        "end_date": "1999-01-31",
        "total": 0.0,
        "categories": [],
    }


async def test_compare_periods_computes_change_and_percent(session):
    result = await tools.compare_periods(session, _this_month(), _last_month(), "Dining")

    current = result["period_a"]["total"]
    previous = result["period_b"]["total"]
    assert result["category"] == "Dining"
    assert current > previous  # the seeded dining spike
    assert result["change"] == round(current - previous, 2)
    assert result["change_pct"] == round((current / previous - 1) * 100, 1)


async def test_compare_periods_without_a_baseline_has_no_percent(session):
    result = await tools.compare_periods(
        session, _this_month(), (date(1999, 1, 1), date(1999, 1, 31)), None
    )

    assert result["category"] == "All categories"
    assert result["period_b"]["total"] == 0.0
    assert result["change"] == result["period_a"]["total"]
    assert result["change_pct"] is None


async def test_recurring_subscriptions_match_the_seeded_charges(session):
    result = await tools.get_recurring_subscriptions(session)

    monthly = {row["merchant"]: row["monthly_amount"] for row in result["subscriptions"]}
    assert {"Netflix", "Spotify", "YouTube Premium", "iCloud+", "Comcast"} <= set(monthly)
    assert monthly["Netflix"] == 15.49
    assert monthly["Comcast"] == 79.99
    assert result["count"] == len(result["subscriptions"])
    assert result["monthly_total"] == round(sum(monthly.values()), 2)


async def test_cashflow_summary_covers_six_months(session):
    result = await tools.get_cashflow_summary(session, 6)

    months = [row["month"] for row in result["monthly"]]
    assert result["months"] == 6
    assert months == sorted(months)
    assert months[-1] == date.today().strftime("%Y-%m")
    assert result["income"] == round(sum(row["income"] for row in result["monthly"]), 2)
    assert result["spending"] == round(sum(row["spending"] for row in result["monthly"]), 2)
    assert result["net"] == round(result["income"] - result["spending"], 2)
    assert result["average_monthly_net"] == round(result["net"] / 6, 2)


async def test_cashflow_summary_matches_the_transactions(session):
    result = await tools.get_cashflow_summary(session, 6)
    start = date.fromisoformat(result["start_date"])
    rows = (
        await session.execute(
            select(Transaction.tx_type, func.sum(Transaction.amount))
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Account.user_id == DEMO_USER_ID,
                Transaction.date >= start,
                Transaction.date <= date.today(),
            )
            .group_by(Transaction.tx_type)
        )
    ).all()
    totals = {tx_type: round(float(total), 2) for tx_type, total in rows}

    assert result["income"] == totals.get("credit", 0.0)
    assert result["spending"] == totals.get("debit", 0.0)


async def test_cashflow_summary_clamps_out_of_range_months(session):
    single = await tools.get_cashflow_summary(session, 0)
    capped = await tools.get_cashflow_summary(session, 999)

    assert single["months"] == 1
    assert len(single["monthly"]) == 1
    assert capped["months"] == tools.MAX_CASHFLOW_MONTHS
    assert len(capped["monthly"]) == tools.MAX_CASHFLOW_MONTHS


def test_keyword_tool_picks_the_tool_from_the_question():
    assert tools.keyword_tool("List my recurring subscriptions") == "get_recurring_subscriptions"
    assert (
        tools.keyword_tool("Compare my dining spend this month vs last month") == "compare_periods"
    )
    assert (
        tools.keyword_tool("What is my cashflow over the last 3 months?") == "get_cashflow_summary"
    )
    assert tools.keyword_tool("Where did my money go this month?") == "get_spending_by_category"


def test_tool_arguments_parse_periods_categories_and_months():
    today = date(2024, 3, 15)

    compare = tools.tool_arguments(
        "compare_periods", "Compare my dining spend this month vs last month", today
    )
    assert compare == {
        "period_a": (date(2024, 3, 1), date(2024, 3, 15)),
        "period_b": (date(2024, 2, 1), date(2024, 2, 29)),
        "category": "Dining",
    }
    last_month = tools.tool_arguments(
        "get_spending_by_category", "What did I spend last month?", today
    )
    assert last_month == {"start_date": date(2024, 2, 1), "end_date": date(2024, 2, 29)}
    assert tools.tool_arguments("get_spending_by_category", "Spending in 2024-01", today) == {
        "start_date": date(2024, 1, 1),
        "end_date": date(2024, 1, 31),
    }
    assert tools.tool_arguments("get_cashflow_summary", "income over the last 3 months", today) == {
        "months": 3
    }
    assert tools.tool_arguments("get_cashflow_summary", "how is my cashflow?", today) == {
        "months": tools.DEFAULT_CASHFLOW_MONTHS
    }
    assert tools.tool_arguments("get_recurring_subscriptions", "List my subscriptions", today) == {}


def test_tool_arguments_ignore_an_impossible_month():
    today = date(2024, 3, 15)

    assert tools.tool_arguments("get_spending_by_category", "Spending in 2024-13", today) == {
        "start_date": date(2024, 3, 1),
        "end_date": date(2024, 3, 15),
    }


async def test_call_tool_wraps_the_tool_result(session):
    result = await tools.call_tool("get_recurring_subscriptions", session, "List my subscriptions")

    assert result["tool"] == "get_recurring_subscriptions"
    assert result["result"] == await tools.get_recurring_subscriptions(session)


async def test_call_tool_rejects_unknown_tools(session):
    with pytest.raises(ValueError):
        await tools.call_tool("drop_tables", session, "anything")
