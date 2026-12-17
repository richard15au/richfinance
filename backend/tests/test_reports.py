import json
from collections import defaultdict
from datetime import date

import pytest
from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from sqlalchemy import delete

from app import cloud
from app.config import settings
from app.db import SessionLocal
from app.main import app
from app.models import ArchivedReport

CURRENT_MONTH_START = date.today().replace(day=1)
CURRENT_MONTH = date.today().strftime("%Y-%m")
CONTAINER = settings.azure_reports_container


class FakeBlob:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def readall(self) -> bytes:
        return self._data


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

    def download_blob(self, name: str) -> FakeBlob:
        if (self.name, name) not in self.service.blobs:
            raise ResourceNotFoundError(name)
        return FakeBlob(self.service.blobs[(self.name, name)])


class FakeBlobService:
    def __init__(self) -> None:
        self.containers: set[str] = set()
        self.blobs: dict[tuple[str, str], bytes] = {}

    def get_container_client(self, name: str) -> FakeContainer:
        return FakeContainer(self, name)


@pytest.fixture
def blob_service():
    service = FakeBlobService()
    app.dependency_overrides[cloud.blob_client] = lambda: service
    yield service
    app.dependency_overrides.pop(cloud.blob_client, None)


async def _delete_report(report_id: int) -> None:
    async with SessionLocal() as session:
        await session.execute(delete(ArchivedReport).where(ArchivedReport.id == report_id))
        await session.commit()


async def _generate(client, month: str = CURRENT_MONTH) -> dict:
    response = await client.post("/api/reports/generate-monthly", json={"month": month})
    assert response.status_code == 200, response.text
    return response.json()


async def test_monthly_summary_matches_the_transactions(client, blob_service):
    month_transactions = (
        await client.get(
            "/api/transactions",
            params={"start": CURRENT_MONTH_START.isoformat(), "end": date.today().isoformat()},
        )
    ).json()
    expected_spending: defaultdict[str, float] = defaultdict(float)
    expected_income = 0.0
    for transaction in month_transactions:
        if transaction["tx_type"] == "debit":
            expected_spending[transaction["category"]] += transaction["amount"]
        else:
            expected_income += transaction["amount"]
    expected_total = sum(expected_spending.values())

    report = await _generate(client)
    try:
        summary = report["summary"]
        assert summary["month"] == CURRENT_MONTH
        assert summary["income"] == pytest.approx(expected_income, abs=0.01)
        assert summary["spending"] == pytest.approx(expected_total, abs=0.01)
        assert summary["net"] == pytest.approx(expected_income - expected_total, abs=0.01)
        assert {row["category"]: round(row["total"], 2) for row in summary["by_category"]} == {
            category: round(total, 2) for category, total in expected_spending.items()
        }
        totals = [row["total"] for row in summary["by_category"]]
        assert totals == sorted(totals, reverse=True)
    finally:
        await _delete_report(report["id"])


async def test_monthly_report_flags_spending_spikes(client, blob_service):
    report = await _generate(client)
    try:
        anomalies = {anomaly["category"]: anomaly for anomaly in report["summary"]["anomalies"]}

        assert "Dining" in anomalies  # seeded spike in the current month
        assert all(anomaly["increase_pct"] > 30 for anomaly in anomalies.values())
        assert all(anomaly["total"] > anomaly["average"] for anomaly in anomalies.values())
    finally:
        await _delete_report(report["id"])


async def test_generate_monthly_archives_the_report_in_azure_blob(client, blob_service):
    report = await _generate(client)
    try:
        blob_name = f"reports/demo/{CURRENT_MONTH}.json"

        assert report["user_id"] == "demo"
        assert report["blob_name"] == blob_name
        assert report["container"] == CONTAINER
        assert CONTAINER in blob_service.containers
        assert json.loads(blob_service.blobs[(CONTAINER, blob_name)]) == report["summary"]
    finally:
        await _delete_report(report["id"])


async def test_generate_monthly_reuses_an_existing_container(client, blob_service):
    blob_service.containers.add(CONTAINER)

    report = await _generate(client)
    try:
        assert (CONTAINER, report["blob_name"]) in blob_service.blobs
    finally:
        await _delete_report(report["id"])


async def test_generate_monthly_for_a_month_without_transactions(client, blob_service):
    report = await _generate(client, "1999-01")
    try:
        assert report["summary"] == {
            "month": "1999-01",
            "income": 0.0,
            "spending": 0.0,
            "net": 0.0,
            "by_category": [],
            "anomalies": [],
        }
        assert report["blob_name"] == "reports/demo/1999-01.json"
    finally:
        await _delete_report(report["id"])


@pytest.mark.parametrize("month", ["2024-13", "2024-00", "yesterday", ""])
async def test_generate_monthly_rejects_invalid_months(client, blob_service, month):
    response = await client.post("/api/reports/generate-monthly", json={"month": month})

    assert response.status_code == 422


async def test_list_reports_returns_archived_months(client, blob_service):
    report = await _generate(client)
    try:
        response = await client.get("/api/reports")

        assert response.status_code == 200
        listed = next(row for row in response.json() if row["id"] == report["id"])
        assert listed == report
    finally:
        await _delete_report(report["id"])


async def test_download_report_streams_the_archived_blob(client, blob_service):
    report = await _generate(client)
    try:
        response = await client.get(f"/api/reports/{report['id']}/download")

        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/json")
        assert response.headers["content-disposition"] == (
            f'attachment; filename="richfinance-{CURRENT_MONTH}.json"'
        )
        assert response.json() == report["summary"]

        blob_service.blobs.pop((CONTAINER, report["blob_name"]))
        missing = await client.get(f"/api/reports/{report['id']}/download")
        assert missing.status_code == 404
    finally:
        await _delete_report(report["id"])


async def test_download_unknown_report_is_404(client, blob_service):
    response = await client.get("/api/reports/987654/download")

    assert response.status_code == 404
