"""Seed the demo user with deterministic synthetic bank data.

Run with ``python -m app.seed``. Idempotent: the demo user's rows are deleted and
re-created, so running it twice never duplicates data.
"""

import asyncio
import random
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal, engine
from app.models import Account, Alert, Budget, ChatSession, Transaction

DEMO_USER_ID = "demo"
RANDOM_SEED = 1337
MONTHS = 4

GROCERY_MERCHANTS = (
    ("Whole Foods", "WHOLEFDS MKT #10234"),
    ("Trader Joe's", "TRADER JOE'S #552"),
    ("Safeway", "SAFEWAY STORE 1234"),
)
DINING_MERCHANTS = (
    ("Sweetgreen", "SWEETGREEN SF"),
    ("Blue Bottle Coffee", "BLUE BOTTLE COFFEE"),
    ("Tartine Bakery", "TARTINE BAKERY"),
    ("Sushi Ran", "SUSHI RAN"),
    ("Chipotle", "CHIPOTLE 2451"),
)
RIDE_MERCHANTS = (
    ("Uber", "UBER *TRIP"),
    ("Lyft", "LYFT *RIDE WED"),
    ("Shell", "SHELL OIL 574125"),
)
SUBSCRIPTIONS = (
    ("Netflix", "NETFLIX.COM", "15.49", 12),
    ("Spotify", "SPOTIFY USA", "11.99", 8),
    ("YouTube Premium", "GOOGLE *YOUTUBE", "13.99", 20),
    ("iCloud+", "APPLE.COM/BILL", "2.99", 3),
)
BUDGETS = {
    "Housing": "1850.00",
    "Groceries": "600.00",
    "Dining": "900.00",
    "Utilities": "250.00",
    "Subscriptions": "60.00",
    "Transport": "200.00",
    "Shopping": "300.00",
}
OPENING_BALANCES = {"checking": "4200.00", "savings": "12500.00", "credit": "0.00"}


def _money(value: str | float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def _month_start(reference: date, months_back: int = 0) -> date:
    month_index = reference.year * 12 + reference.month - 1 - months_back
    year, month = divmod(month_index, 12)
    return date(year, month + 1, 1)


def _days_in_month(reference: date) -> int:
    return (_month_start(reference, -1) - timedelta(days=1)).day


def _accounts() -> dict[str, Account]:
    return {
        "checking": Account(
            user_id=DEMO_USER_ID,
            name="Everyday Checking",
            account_type="checking",
            currency="USD",
            balance=_money(OPENING_BALANCES["checking"]),
        ),
        "savings": Account(
            user_id=DEMO_USER_ID,
            name="High-Yield Savings",
            account_type="savings",
            currency="USD",
            balance=_money(OPENING_BALANCES["savings"]),
        ),
        "credit": Account(
            user_id=DEMO_USER_ID,
            name="RichFinance Credit Card",
            account_type="credit",
            currency="USD",
            balance=_money(OPENING_BALANCES["credit"]),
        ),
    }


def _build_transactions(accounts: dict[str, Account], today: date) -> list[Transaction]:
    rng = random.Random(RANDOM_SEED)
    rows: list[Transaction] = []

    for months_back in range(MONTHS - 1, -1, -1):
        start = _month_start(today, months_back)
        # The current month only has data up to today.
        last_day = today.day if months_back == 0 else _days_in_month(start)

        def add(
            account_key: str,
            day: int,
            merchant: str,
            raw_description: str,
            category: str,
            amount: str | float,
            tx_type: str = "debit",
            is_recurring: bool = False,
        ) -> None:
            rows.append(
                Transaction(
                    account_id=accounts[account_key].id,
                    date=start + timedelta(days=min(max(day, 1), last_day) - 1),
                    merchant=merchant,
                    raw_description=raw_description,
                    category=category,
                    amount=_money(amount),
                    tx_type=tx_type,
                    is_recurring=is_recurring,
                )
            )

        # Income and fixed costs on checking.
        add("checking", 1, "Acme Corp Payroll", "DIRECT DEPOSIT ACME CORP", "Income", "3200.00", "credit")
        add("checking", 15, "Acme Corp Payroll", "DIRECT DEPOSIT ACME CORP", "Income", "3200.00", "credit")
        add("checking", 1, "Skyline Apartments", "RENT PAYMENT SKYLINE 4821", "Housing", "1850.00")
        add("checking", 5, "City Power & Water", "CITY POWER AND WATER UTIL", "Utilities", rng.uniform(95, 165))
        add("checking", 7, "Comcast", "XFINITY INTERNET", "Utilities", "79.99", is_recurring=True)

        # Savings: monthly transfer in plus interest.
        add("savings", 1, "RichFinance", "TRANSFER FROM CHECKING", "Transfer", "500.00", "credit")
        add("savings", 28, "RichFinance", "INTEREST PAYMENT", "Income", rng.uniform(9, 15), "credit")

        # Recurring subscriptions on the credit card.
        for merchant, raw, amount, billing_day in SUBSCRIPTIONS:
            add("credit", billing_day, merchant, raw, "Subscriptions", amount, is_recurring=True)

        # Everyday card spending.
        for index, day in enumerate((3, 10, 17, 24)):
            merchant, raw = GROCERY_MERCHANTS[index % len(GROCERY_MERCHANTS)]
            add("credit", day, merchant, raw, "Groceries", rng.uniform(65, 175))
        for _ in range(5):
            merchant, raw = rng.choice(DINING_MERCHANTS)
            add("credit", rng.randint(2, 28), merchant, raw, "Dining", rng.uniform(14, 72))
        for _ in range(3):
            merchant, raw = rng.choice(RIDE_MERCHANTS)
            add("credit", rng.randint(2, 28), merchant, raw, "Transport", rng.uniform(18, 48))
        add("credit", rng.randint(8, 22), "Amazon", "AMAZON MKTPLACE PMTS", "Shopping", rng.uniform(25, 140))
        add("credit", rng.randint(8, 22), "Target", "TARGET STORE 0221", "Shopping", rng.uniform(20, 90))
        add("credit", 26, "RichFinance Card Payment", "PAYMENT RECEIVED - THANK YOU", "Transfer", "1000.00", "credit")

        if months_back == 0:
            # Spending spike: dining way above every previous month.
            for day in (2, 5, 8, 11, 14, 17):
                merchant, raw = rng.choice(DINING_MERCHANTS)
                add("credit", day, merchant, raw, "Dining", rng.uniform(160, 240))
            # Duplicate charges: one billed twice the same day, one repeated the next day.
            for _ in range(2):
                add("credit", 9, "Equinox", "EQUINOX SAN FRANCISCO", "Health", "52.00")
            for day in (19, 20):
                add("credit", day, "Uber", "UBER *TRIP DUPLICATE", "Transport", "24.50")

    return rows


def _apply_balances(accounts: dict[str, Account], transactions: list[Transaction]) -> None:
    for key, account in accounts.items():
        balance = _money(OPENING_BALANCES[key])
        for tx in transactions:
            if tx.account_id == account.id:
                balance += tx.amount if tx.tx_type == "credit" else -tx.amount
        account.balance = balance


def _budgets(today: date) -> list[Budget]:
    month = today.strftime("%Y-%m")
    return [
        Budget(user_id=DEMO_USER_ID, category=category, monthly_limit=_money(limit), month=month)
        for category, limit in BUDGETS.items()
    ]


async def _clear(session: AsyncSession) -> None:
    # transactions/chat_messages go with their parents via ON DELETE CASCADE.
    await session.execute(delete(Account).where(Account.user_id == DEMO_USER_ID))
    await session.execute(delete(Budget).where(Budget.user_id == DEMO_USER_ID))
    await session.execute(delete(Alert).where(Alert.user_id == DEMO_USER_ID))
    await session.execute(delete(ChatSession).where(ChatSession.user_id == DEMO_USER_ID))


async def seed() -> None:
    try:
        async with SessionLocal() as session:
            await _clear(session)
            accounts = _accounts()
            session.add_all(accounts.values())
            await session.flush()
            today = date.today()
            transactions = _build_transactions(accounts, today)
            session.add_all(transactions)
            _apply_balances(accounts, transactions)
            session.add_all(_budgets(today))
            await session.commit()
    finally:
        # Release pooled connections so the function is safe to call from another event loop.
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())
