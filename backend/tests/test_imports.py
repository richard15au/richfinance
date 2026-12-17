import json
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app import cloud
from app.config import settings
from app.db import SessionLocal
from app.main import app
from app.models import Transaction
from app.worker import CsvImportError, parse_csv, process_import

SAMPLE_CSV = (
    "date,description,amount\n"
    "2024-03-02,NETFLIX.COM,-15.49\n"
    "2024-03-03,WHOLEFDS MKT #10234,-82.10\n"
    "2024-03-04,DIRECT DEPOSIT ACME CORP,3200.00\n"
)


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}

    def put_object(self, Bucket, Key, Body, **kwargs):  # noqa: N803 (boto3 naming)
        self.objects[(Bucket, Key)] = Body


class FakeSQS:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def get_queue_url(self, QueueName):  # noqa: N803
        return {"QueueUrl": f"http://localhost:4566/000000000000/{QueueName}"}

    def send_message(self, QueueUrl, MessageBody):  # noqa: N803
        self.sent.append({"queue_url": QueueUrl, "body": json.loads(MessageBody)})


@pytest.fixture
def fakes():
    s3, sqs = FakeS3(), FakeSQS()
    app.dependency_overrides[cloud.s3_client] = lambda: s3
    app.dependency_overrides[cloud.sqs_client] = lambda: sqs
    yield s3, sqs
    app.dependency_overrides.pop(cloud.s3_client, None)
    app.dependency_overrides.pop(cloud.sqs_client, None)


async def _delete_import(s3_key: str) -> None:
    async with SessionLocal() as session:
        await session.execute(delete(Transaction).where(Transaction.source_s3_key == s3_key))
        await session.commit()


def test_parse_csv_keeps_the_sign_of_each_amount():
    assert parse_csv(SAMPLE_CSV) == [
        (date(2024, 3, 2), "NETFLIX.COM", Decimal("-15.49")),
        (date(2024, 3, 3), "WHOLEFDS MKT #10234", Decimal("-82.10")),
        (date(2024, 3, 4), "DIRECT DEPOSIT ACME CORP", Decimal("3200.00")),
    ]


def test_parse_csv_tolerates_whitespace_bom_and_blank_lines():
    csv_text = "\ufeff Date , Description , Amount \n2024-03-02, NETFLIX.COM ,-15.49\n,\n"

    assert parse_csv(csv_text) == [(date(2024, 3, 2), "NETFLIX.COM", Decimal("-15.49"))]


@pytest.mark.parametrize(
    ("csv_text", "message"),
    [
        ("", "empty"),
        ("date,description\n2024-03-02,NETFLIX.COM\n", "missing columns: amount"),
        ("date,description,amount\n02/03/2024,NETFLIX.COM,-15.49\n", "line 2"),
        ("date,description,amount\n2024-03-02,NETFLIX.COM,minus fifteen\n", "line 2"),
        ("date,description,amount\n2024-03-02,NETFLIX.COM,NaN\n", "line 2"),
        ("date,description,amount\n2024-03-02,,-15.49\n", "line 2"),
    ],
)
def test_parse_csv_rejects_malformed_rows(csv_text, message):
    with pytest.raises(CsvImportError, match=message):
        parse_csv(csv_text)


async def test_process_import_inserts_categorized_transactions(client):
    s3_key = "imports/test-process-import.csv"
    account_id = (await client.get("/api/accounts")).json()[0]["id"]

    async with SessionLocal() as session:
        inserted = await process_import(session, SAMPLE_CSV, account_id, s3_key)

    try:
        assert inserted == 3
        async with SessionLocal() as session:
            rows = (
                await session.scalars(
                    select(Transaction)
                    .where(Transaction.source_s3_key == s3_key)
                    .order_by(Transaction.date)
                )
            ).all()
        assert [
            (
                row.date.isoformat(),
                row.merchant,
                row.category,
                float(row.amount),
                row.tx_type,
                row.is_recurring,
            )
            for row in rows
        ] == [
            ("2024-03-02", "Netflix", "Subscriptions", 15.49, "debit", True),
            ("2024-03-03", "Whole Foods", "Groceries", 82.10, "debit", False),
            ("2024-03-04", "Acme Corp Payroll", "Income", 3200.00, "credit", False),
        ]
    finally:
        await _delete_import(s3_key)


async def test_process_import_rejects_unknown_account():
    async with SessionLocal() as session:
        with pytest.raises(ValueError, match="unknown account_id"):
            await process_import(session, SAMPLE_CSV, 987654, "imports/unknown-account.csv")


async def test_process_import_rejects_bad_csv_without_inserting(client):
    s3_key = "imports/test-bad-csv.csv"
    account_id = (await client.get("/api/accounts")).json()[0]["id"]

    async with SessionLocal() as session:
        with pytest.raises(CsvImportError):
            await process_import(
                session, "date,description\n2024-03-02,NETFLIX.COM\n", account_id, s3_key
            )

    async with SessionLocal() as session:
        stored = await session.scalars(
            select(Transaction).where(Transaction.source_s3_key == s3_key)
        )
        assert stored.all() == []


async def test_import_csv_uploads_to_s3_and_queues_the_key(client, fakes):
    s3, sqs = fakes
    account_id = (await client.get("/api/accounts")).json()[0]["id"]

    response = await client.post(
        "/api/transactions/import-csv",
        files={"file": ("statement.csv", SAMPLE_CSV.encode(), "text/csv")},
        data={"account_id": str(account_id)},
    )

    assert response.status_code == 202
    s3_key = response.json()["s3_key"]
    assert s3_key.startswith("imports/") and s3_key.endswith(".csv")
    assert s3.objects == {(settings.s3_upload_bucket, s3_key): SAMPLE_CSV.encode()}
    assert sqs.sent == [
        {
            "queue_url": f"http://localhost:4566/000000000000/{settings.sqs_import_queue_name}",
            "body": {"s3_key": s3_key, "account_id": account_id},
        }
    ]


async def test_import_csv_accepts_account_id_from_the_query_string(client, fakes):
    s3, _ = fakes
    account_id = (await client.get("/api/accounts")).json()[0]["id"]

    response = await client.post(
        "/api/transactions/import-csv",
        params={"account_id": account_id},
        files={"file": ("statement.csv", SAMPLE_CSV.encode(), "text/csv")},
    )

    assert response.status_code == 202
    assert len(s3.objects) == 1


async def test_import_csv_requires_an_account(client, fakes):
    response = await client.post(
        "/api/transactions/import-csv",
        files={"file": ("statement.csv", SAMPLE_CSV.encode(), "text/csv")},
    )

    assert response.status_code == 422


async def test_import_csv_rejects_unknown_account(client, fakes):
    response = await client.post(
        "/api/transactions/import-csv",
        data={"account_id": "987654"},
        files={"file": ("statement.csv", SAMPLE_CSV.encode(), "text/csv")},
    )

    assert response.status_code == 404


async def test_import_csv_rejects_non_csv_content(client, fakes):
    account_id = (await client.get("/api/accounts")).json()[0]["id"]

    response = await client.post(
        "/api/transactions/import-csv",
        data={"account_id": str(account_id)},
        files={"file": ("statement.pdf", b"%PDF-1.7", "application/pdf")},
    )

    assert response.status_code == 415


async def test_import_csv_rejects_empty_files(client, fakes):
    account_id = (await client.get("/api/accounts")).json()[0]["id"]

    response = await client.post(
        "/api/transactions/import-csv",
        data={"account_id": str(account_id)},
        files={"file": ("statement.csv", b"", "text/csv")},
    )

    assert response.status_code == 400


async def test_import_csv_rejects_oversize_files(client, fakes):
    account_id = (await client.get("/api/accounts")).json()[0]["id"]
    oversize = b"date,description,amount\n" + b"x" * 1_000_000

    response = await client.post(
        "/api/transactions/import-csv",
        data={"account_id": str(account_id)},
        files={"file": ("statement.csv", oversize, "text/csv")},
    )

    assert response.status_code == 413
