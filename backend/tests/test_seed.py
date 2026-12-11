from collections import defaultdict
from datetime import date

from app.seed import MONTHS, seed


def _signature(transactions: list[dict]) -> list[tuple]:
    return sorted(
        (t["date"], t["merchant"], t["category"], t["amount"], t["tx_type"]) for t in transactions
    )


async def _transactions(client) -> list[dict]:
    return (await client.get("/api/transactions")).json()


def _month_start(months_back: int) -> date:
    month_index = date.today().year * 12 + date.today().month - 1 - months_back
    year, month = divmod(month_index, 12)
    return date(year, month + 1, 1)


async def test_seed_covers_four_months_of_data(client):
    dates = [date.fromisoformat(t["date"]) for t in await _transactions(client)]

    assert len({(d.year, d.month) for d in dates}) == MONTHS
    assert min(dates) >= _month_start(MONTHS - 1)
    assert max(dates) <= date.today()


async def test_seed_has_every_recurring_subscription(client):
    recurring = {
        (t["merchant"], t["category"]) for t in await _transactions(client) if t["is_recurring"]
    }

    assert {
        ("Netflix", "Subscriptions"),
        ("Spotify", "Subscriptions"),
        ("YouTube Premium", "Subscriptions"),
    } <= recurring


async def test_seed_has_duplicate_charges_within_48h(client):
    debits = [t for t in await _transactions(client) if t["tx_type"] == "debit"]
    dates_by_charge: dict[tuple, list[date]] = defaultdict(list)
    for transaction in debits:
        key = (transaction["account_id"], transaction["merchant"], transaction["amount"])
        dates_by_charge[key].append(date.fromisoformat(transaction["date"]))

    duplicates = [
        dates
        for dates in dates_by_charge.values()
        if len(dates) >= 2 and (max(dates) - min(dates)).days <= 2
    ]

    assert len(duplicates) >= 2
    assert any(len(dates) != len(set(dates)) for dates in duplicates)


async def test_seed_has_spending_spike_in_latest_month(client):
    monthly: dict[tuple[int, int], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for transaction in await _transactions(client):
        if transaction["tx_type"] == "debit":
            day = date.fromisoformat(transaction["date"])
            monthly[(day.year, day.month)][transaction["category"]] += transaction["amount"]

    latest = max(monthly)
    previous = [totals for month, totals in monthly.items() if month != latest]
    assert previous

    averages = {
        category: sum(totals.get(category, 0.0) for totals in previous) / len(previous)
        for category in monthly[latest]
    }

    assert any(
        total > 2 * averages[category]
        for category, total in monthly[latest].items()
        if averages[category] > 0
    )


async def test_seed_is_idempotent(client):
    before = await _transactions(client)
    accounts_before = len((await client.get("/api/accounts")).json())
    budgets_before = len((await client.get("/api/budgets")).json())

    await seed()

    after = await _transactions(client)
    assert _signature(after) == _signature(before)
    assert len((await client.get("/api/accounts")).json()) == accounts_before
    assert len((await client.get("/api/budgets")).json()) == budgets_before
