"""Alert rules on small fixtures, plus the /api/alerts endpoints with a fake blob client."""

import json
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal

import pytest
from azure.core.exceptions import ResourceExistsError
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app import cloud
from app.alerts_engine import (
    budget_exceeded,
    duplicate_charges,
    recurring_renewals,
    spending_spikes,
)
from app.config import settings
from app.db import SessionLocal
from app.models import Alert, Transaction
from app.routers import alerts
from app.seed import DEMO_USER_ID

CONTAINER = settings.azure_reports_container

# The orchestrator registers the router in main.py, so mount just this API here.
app = FastAPI()
app.include_router(alerts.router)


class FakeContainer:
    def __init__(self, service: "FakeBlobService", name: str) -> None:
        self.service = service
        self.name = name

    def create_container(self) -> None:
        if self.name in self.service.containers:
            raise ResourceExistsError(f"container {self.name} already exists")
        self.service.containers.add(self.name)

    def upload_blob(self, name: str, data: bytes, overwrite: bool = False) -> None:
        self.service.blobs[(self.name, name)] = data


class FakeBlobService:
    def __init__(self) -> None:
        self.containers: set[str] = set()
        self.blobs: dict[tuple[str, str], bytes] = {}

    def get_container_client(self, name: str) -> FakeContainer:
        return FakeContainer(self, name)


class BrokenBlobService:
    def get_container_client(self, name: str) -> FakeContainer:
        raise RuntimeError("floci-az is unreachable")


@pytest.fixture
def blob_service():
    service = FakeBlobService()
    app.dependency_overrides[cloud.blob_client] = lambda: service
    yield service
    app.dependency_overrides.pop(cloud.blob_client, None)


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


@pytest.fixture
async def no_alerts():
    """Every test starts and ends with no stored alert for the demo user."""

    async def clear() -> None:
        async with SessionLocal() as session:
            await session.execute(delete(Alert).where(Alert.user_id == DEMO_USER_ID))
            await session.commit()

    await clear()
    yield
    await clear()


def _charge(
    day: date,
    amount: str = "52.00",
    merchant: str = "Equinox",
    *,
    account_id: int = 1,
    recurring: bool = False,
) -> Transaction:
    return Transaction(
        account_id=account_id,
        date=day,
        merchant=merchant,
        raw_description=merchant.upper(),
        category="Health",
        amount=Decimal(amount),
        tx_type="debit",
        is_recurring=recurring,
    )


def test_spending_spike_flags_a_category_over_30_pct_above_its_3_month_average():
    # $400 this month against a three-month average of $600 / 3 = $200.
    drafts = spending_spikes({"Dining": Decimal("400")}, {"Dining": Decimal("600")}, "2026-01")

    assert len(drafts) == 1
    assert drafts[0].alert_type == "spending_spike"
    assert "Dining" in drafts[0].title and "2026-01" in drafts[0].title
    assert "$400.00" in drafts[0].details and "100.0%" in drafts[0].details


def test_spending_spike_ignores_increases_up_to_30_pct():
    previous = {"Dining": Decimal("600")}  # a three-month average of $200

    assert spending_spikes({"Dining": Decimal("260")}, previous, "2026-01") == []
    assert spending_spikes({"Dining": Decimal("261")}, previous, "2026-01")


def test_spending_spike_ignores_categories_without_history():
    assert spending_spikes({"Travel": Decimal("900")}, {}, "2026-01") == []


def test_duplicate_charge_flags_the_same_charge_twice_on_one_day():
    drafts = duplicate_charges([_charge(date(2026, 1, 9)), _charge(date(2026, 1, 9))])

    assert [draft.alert_type for draft in drafts] == ["duplicate_charge"]
    assert "Equinox" in drafts[0].title and "$52.00" in drafts[0].title
    assert "2026-01-09" in drafts[0].title


def test_duplicate_charge_flags_a_charge_repeated_the_next_day():
    charges = [
        _charge(date(2026, 1, 19), "24.50", "Uber"),
        _charge(date(2026, 1, 20), "24.50", "Uber"),
    ]

    drafts = duplicate_charges(charges)

    assert len(drafts) == 1
    assert "Uber" in drafts[0].title and "2026-01-20" in drafts[0].title


def test_duplicate_charge_ignores_charges_more_than_48_hours_apart():
    charges = [_charge(date(2026, 1, 1)), _charge(date(2026, 1, 4))]

    assert duplicate_charges(charges) == []


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (_charge(date(2026, 1, 9), account_id=2), _charge(date(2026, 1, 9))),
        (_charge(date(2026, 1, 9), "52.01"), _charge(date(2026, 1, 9))),
        (_charge(date(2026, 1, 9), merchant="Uber"), _charge(date(2026, 1, 9))),
    ],
)
def test_duplicate_charge_needs_the_same_account_merchant_and_amount(first, second):
    assert duplicate_charges([first, second]) == []


def test_recurring_renewal_is_flagged_within_seven_days():
    charge = _charge(date(2026, 1, 12), "15.49", "Netflix", recurring=True)

    drafts = recurring_renewals([charge], date(2026, 2, 5))  # expected again on 2026-02-12

    assert [draft.alert_type for draft in drafts] == ["recurring_subscription"]
    assert "Netflix" in drafts[0].title and "2026-02-12" in drafts[0].title


def test_recurring_renewal_ignores_renewals_more_than_seven_days_out():
    charge = _charge(date(2026, 1, 12), "15.49", "Netflix", recurring=True)

    assert recurring_renewals([charge], date(2026, 2, 4)) == []  # eight days out
    assert recurring_renewals([charge], date(2026, 2, 12))  # due today


def test_recurring_renewal_ignores_renewals_already_in_the_past():
    charge = _charge(date(2026, 1, 12), "15.49", "Netflix", recurring=True)

    assert recurring_renewals([charge], date(2026, 2, 13)) == []


def test_recurring_renewal_uses_the_latest_charge_and_clamps_the_month_end():
    charges = [
        _charge(date(2025, 12, 31), "2.99", "iCloud+", recurring=True),
        _charge(date(2026, 1, 31), "2.99", "iCloud+", recurring=True),
    ]

    drafts = recurring_renewals(charges, date(2026, 2, 25))

    assert len(drafts) == 1
    assert "2026-02-28" in drafts[0].title  # February has no 31st


def test_budget_exceeded_flags_spending_over_the_limit():
    drafts = budget_exceeded({"Dining": Decimal("950")}, {"Dining": Decimal("900")}, "2026-01")

    assert [draft.alert_type for draft in drafts] == ["budget_exceeded"]
    assert "Dining" in drafts[0].title and "2026-01" in drafts[0].title
    assert "$950.00" in drafts[0].details


def test_budget_exceeded_ignores_limits_that_are_met():
    limits = {"Dining": Decimal("900"), "Groceries": Decimal("50")}

    assert budget_exceeded({"Dining": Decimal("900")}, limits, "2026-01") == []
    assert budget_exceeded({"Groceries": Decimal("50")}, limits, "2026-01") == []
    assert budget_exceeded({"Travel": Decimal("800")}, limits, "2026-01") == []


async def _scan(client) -> list[dict]:
    response = await client.post("/api/alerts/scan")
    assert response.status_code == 200, response.text
    return response.json()


async def test_scan_reports_the_seeded_anomalies(client, blob_service, no_alerts):
    alerts = await _scan(client)

    titles: dict[str, list[str]] = defaultdict(list)
    for alert in alerts:
        titles[alert["alert_type"]].append(alert["title"])
    assert any("Dining" in title for title in titles["spending_spike"])
    assert any("Equinox" in title for title in titles["duplicate_charge"])
    assert any("Uber" in title for title in titles["duplicate_charge"])
    assert any("Dining" in title for title in titles["budget_exceeded"])
    assert all(alert["is_read"] is False for alert in alerts)


async def test_rescanning_does_not_duplicate_alerts(client, blob_service, no_alerts):
    first = await _scan(client)

    second = await _scan(client)

    assert first
    assert second == first
    assert len({alert["id"] for alert in second}) == len(second)


async def test_rescanning_keeps_the_read_state_of_existing_alerts(client, blob_service, no_alerts):
    alerts = await _scan(client)
    await client.post(f"/api/alerts/{alerts[0]['id']}/read")

    await _scan(client)

    unread = (await client.get("/api/alerts", params={"unread": True})).json()
    assert alerts[0]["id"] not in {alert["id"] for alert in unread}
    assert len((await client.get("/api/alerts")).json()) == len(alerts)


async def test_scan_uploads_the_audit_snapshot_to_the_reports_container(
    client, blob_service, no_alerts
):
    alerts = await _scan(client)

    assert CONTAINER in blob_service.containers
    names = [name for container, name in blob_service.blobs if container == CONTAINER]
    assert len(names) == 1
    assert names[0].startswith(f"audit/{DEMO_USER_ID}/")
    stamp = names[0].removeprefix(f"audit/{DEMO_USER_ID}/").removesuffix(".json")
    datetime.strptime(stamp, "%Y%m%dT%H%M%SZ")

    snapshot = json.loads(blob_service.blobs[(CONTAINER, names[0])])
    assert snapshot["user_id"] == DEMO_USER_ID
    assert snapshot["generated_at"]
    assert snapshot["alerts"] == [
        {field: alert[field] for field in ("id", "alert_type", "title", "details", "is_read")}
        for alert in alerts
    ]


async def test_scan_returns_the_alerts_when_the_snapshot_upload_fails(client, no_alerts):
    app.dependency_overrides[cloud.blob_client] = lambda: BrokenBlobService()
    try:
        response = await client.post("/api/alerts/scan")
    finally:
        app.dependency_overrides.pop(cloud.blob_client, None)

    assert response.status_code == 200, response.text
    assert response.json()


async def test_list_alerts_is_empty_before_the_first_scan(client, no_alerts):
    assert (await client.get("/api/alerts")).json() == []
    assert (await client.get("/api/alerts", params={"unread": True})).json() == []


async def test_reading_an_alert_marks_it_read(client, blob_service, no_alerts):
    alerts = await _scan(client)
    target = alerts[0]

    response = await client.post(f"/api/alerts/{target['id']}/read")

    assert response.status_code == 200
    assert response.json()["id"] == target["id"]
    assert response.json()["is_read"] is True
    unread = (await client.get("/api/alerts", params={"unread": True})).json()
    assert target["id"] not in {alert["id"] for alert in unread}
    listed = {alert["id"]: alert for alert in (await client.get("/api/alerts")).json()}
    assert listed[target["id"]]["is_read"] is True


async def test_reading_an_unknown_alert_is_404(client):
    response = await client.post("/api/alerts/987654/read")

    assert response.status_code == 404


async def test_reading_another_users_alert_is_404(client):
    async with SessionLocal() as session:
        foreign = Alert(
            user_id="someone-else",
            alert_type="spending_spike",
            title="Spending spike in 2026-01: Dining",
            details="not the demo user's alert",
        )
        session.add(foreign)
        await session.commit()
        foreign_id = foreign.id
    try:
        response = await client.post(f"/api/alerts/{foreign_id}/read")
    finally:
        async with SessionLocal() as session:
            await session.execute(delete(Alert).where(Alert.id == foreign_id))
            await session.commit()

    assert response.status_code == 404
