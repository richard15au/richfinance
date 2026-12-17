"""The import queue carries native S3 event notifications and direct messages."""

import io
import json
from urllib.parse import quote

import pytest
from sqlalchemy import delete, select

from app.db import SessionLocal
from app.models import Transaction
from app.worker import parse_sqs_body, process_import, run_once

SAMPLE_CSV = (
    "date,description,amount\n"
    "2024-03-02,NETFLIX.COM,-15.49\n"
    "2024-03-03,WHOLEFDS MKT #10234,-82.10\n"
    "2024-03-04,DIRECT DEPOSIT ACME CORP,3200.00\n"
)
QUEUE_URL = "http://localhost:4566/000000000000/csv-import-queue"


def s3_event(key: str) -> str:
    """What S3 (and floci) posts to the queue for an ObjectCreated event."""
    return json.dumps(
        {
            "Records": [
                {
                    "eventName": "ObjectCreated:Put",
                    "eventSource": "aws:s3",
                    "s3": {
                        "bucket": {"name": "richfinance-uploads"},
                        "object": {"key": quote(key), "size": 123},
                    },
                }
            ]
        }
    )


class FakeS3:
    def __init__(self, body: bytes) -> None:
        self.body = body

    def get_object(self, Bucket, Key):  # noqa: N803 (boto3 naming)
        return {"Body": io.BytesIO(self.body)}


class FakeSQS:
    def __init__(self, bodies: list[str]) -> None:
        self.bodies = list(bodies)
        self.deleted: list[str] = []

    def receive_message(self, QueueUrl, MaxNumberOfMessages, WaitTimeSeconds):  # noqa: N803
        if not self.bodies:
            return {}
        return {"Messages": [{"Body": self.bodies.pop(0), "ReceiptHandle": "receipt-handle"}]}

    def delete_message(self, QueueUrl, ReceiptHandle):  # noqa: N803
        self.deleted.append(ReceiptHandle)


async def _delete_import(s3_key: str) -> None:
    async with SessionLocal() as session:
        await session.execute(delete(Transaction).where(Transaction.source_s3_key == s3_key))
        await session.commit()


def test_parse_sqs_body_reads_an_s3_event_notification():
    body = s3_event("imports/7/9f1c2f0e-1f4e-4b8c-9a6d-0f2b1c3d4e5f.csv")

    assert parse_sqs_body(body) == ("imports/7/9f1c2f0e-1f4e-4b8c-9a6d-0f2b1c3d4e5f.csv", 7)


def test_parse_sqs_body_unquotes_the_s3_key():
    body = s3_event("imports/12/march statement.csv")

    assert parse_sqs_body(body) == ("imports/12/march statement.csv", 12)


def test_parse_sqs_body_ignores_the_s3_test_event():
    body = json.dumps({"Service": "Amazon S3", "Event": "s3:TestEvent", "Bucket": "b"})

    assert parse_sqs_body(body) is None


def test_parse_sqs_body_reads_the_direct_message():
    body = json.dumps({"s3_key": "imports/55/upload.csv", "account_id": 55})

    assert parse_sqs_body(body) == ("imports/55/upload.csv", 55)


@pytest.mark.parametrize(
    "body",
    [
        s3_event("statements/7/upload.csv"),  # outside the imports/ prefix
        s3_event("imports/upload.csv"),  # no account ID in the key
        s3_event("imports/seven/upload.csv"),  # account ID is not a number
        json.dumps([]),
    ],
)
def test_parse_sqs_body_ignores_messages_that_import_nothing(body):
    assert parse_sqs_body(body) is None


async def test_process_import_skips_a_key_that_is_already_stored(client):
    account_id = (await client.get("/api/accounts")).json()[0]["id"]
    s3_key = f"imports/{account_id}/test-duplicate.csv"

    try:
        async with SessionLocal() as session:
            assert await process_import(session, SAMPLE_CSV, account_id, s3_key) == 3
        async with SessionLocal() as session:
            assert await process_import(session, SAMPLE_CSV, account_id, s3_key) == 0
        async with SessionLocal() as session:
            stored = await session.scalars(
                select(Transaction).where(Transaction.source_s3_key == s3_key)
            )
        assert len(stored.all()) == 3
    finally:
        await _delete_import(s3_key)


async def test_run_once_imports_an_s3_event_then_ignores_the_direct_message_for_it(client):
    account_id = (await client.get("/api/accounts")).json()[0]["id"]
    s3_key = f"imports/{account_id}/test-run-once.csv"
    sqs = FakeSQS(
        [s3_event(s3_key), json.dumps({"s3_key": s3_key, "account_id": account_id})]
    )
    s3 = FakeS3(SAMPLE_CSV.encode())

    try:
        assert await run_once(sqs, s3, QUEUE_URL) == 3
        assert await run_once(sqs, s3, QUEUE_URL) == 0
        assert sqs.deleted == ["receipt-handle", "receipt-handle"]
    finally:
        await _delete_import(s3_key)


async def test_run_once_drops_a_message_that_imports_nothing():
    sqs = FakeSQS([json.dumps({"Service": "Amazon S3", "Event": "s3:TestEvent"})])

    assert await run_once(sqs, FakeS3(b""), QUEUE_URL) == 0
    assert sqs.deleted == ["receipt-handle"]
