from collections import defaultdict
from datetime import date

CURRENT_MONTH_START = date.today().replace(day=1)
CURRENT_MONTH = date.today().strftime("%Y-%m")


async def test_health(client):
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_cors_allows_frontend_origin(client):
    response = await client.get("/health", headers={"Origin": "http://localhost:3000"})

    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


async def test_accounts(client):
    response = await client.get("/api/accounts")

    assert response.status_code == 200
    accounts = response.json()
    assert {account["account_type"] for account in accounts} == {"checking", "savings", "credit"}
    assert {account["name"] for account in accounts} == {
        "Everyday Checking",
        "High-Yield Savings",
        "RichFinance Credit Card",
    }
    assert all(account["currency"] == "USD" for account in accounts)
    assert all(isinstance(account["balance"], float) for account in accounts)
    assert next(a for a in accounts if a["account_type"] == "savings")["balance"] > 0


async def test_transactions(client):
    response = await client.get("/api/transactions")

    assert response.status_code == 200
    transactions = response.json()
    assert len(transactions) > 50
    assert {"account_id", "date", "merchant", "category", "amount", "tx_type", "is_recurring"} <= set(
        transactions[0]
    )
    dates = [transaction["date"] for transaction in transactions]
    assert dates == sorted(dates, reverse=True)


async def test_transactions_filter_by_account(client):
    account_id = (await client.get("/api/accounts")).json()[0]["id"]

    transactions = (await client.get("/api/transactions", params={"account_id": account_id})).json()

    assert transactions
    assert {transaction["account_id"] for transaction in transactions} == {account_id}


async def test_transactions_filter_by_dates_and_category(client):
    params = {
        "start": CURRENT_MONTH_START.isoformat(),
        "end": date.today().isoformat(),
        "category": "Dining",
    }

    transactions = (await client.get("/api/transactions", params=params)).json()

    assert transactions
    assert {transaction["category"] for transaction in transactions} == {"Dining"}
    assert all(
        CURRENT_MONTH_START <= date.fromisoformat(transaction["date"]) <= date.today()
        for transaction in transactions
    )


async def test_transactions_rejects_invalid_filter(client):
    response = await client.get("/api/transactions", params={"account_id": "abc"})

    assert response.status_code == 422


async def test_spending_by_category_sums_debits(client):
    expected: dict[str, float] = defaultdict(float)
    for transaction in (await client.get("/api/transactions")).json():
        if transaction["tx_type"] == "debit":
            expected[transaction["category"]] += transaction["amount"]

    response = await client.get("/api/spending/by-category")

    assert response.status_code == 200
    spending = response.json()
    assert {row["category"]: round(row["total"], 2) for row in spending} == {
        category: round(total, 2) for category, total in expected.items()
    }
    totals = [row["total"] for row in spending]
    assert totals == sorted(totals, reverse=True)
    assert "Income" not in {row["category"] for row in spending}


async def test_spending_by_category_date_range(client):
    params = {"start": CURRENT_MONTH_START.isoformat(), "end": date.today().isoformat()}
    transactions = (await client.get("/api/transactions", params=params)).json()
    expected = sum(t["amount"] for t in transactions if t["tx_type"] == "debit")

    spending = (await client.get("/api/spending/by-category", params=params)).json()

    assert spending
    assert round(sum(row["total"] for row in spending), 2) == round(expected, 2)


async def test_spending_by_category_rejects_invalid_date(client):
    response = await client.get("/api/spending/by-category", params={"start": "yesterday"})

    assert response.status_code == 422


async def test_budgets_default_to_current_month(client):
    response = await client.get("/api/budgets")

    assert response.status_code == 200
    budgets = response.json()
    assert {budget["month"] for budget in budgets} == {date.today().strftime("%Y-%m")}
    assert {budget["category"] for budget in budgets} >= {"Housing", "Dining", "Groceries"}
    assert all(isinstance(budget["monthly_limit"], float) for budget in budgets)
    assert all(budget["monthly_limit"] > 0 for budget in budgets)


async def test_budgets_explicit_month(client):
    current = (await client.get("/api/budgets")).json()

    explicit = (await client.get("/api/budgets", params={"month": CURRENT_MONTH})).json()

    assert explicit == current


async def test_budgets_unknown_month_is_empty(client):
    response = await client.get("/api/budgets", params={"month": "1999-01"})

    assert response.status_code == 200
    assert response.json() == []


async def test_budgets_reject_invalid_month(client):
    response = await client.get("/api/budgets", params={"month": "2024-13"})

    assert response.status_code == 422
