"""CSV import worker. Run with ``python -m app.worker``.

Long-polls the import queue, downloads the CSV from S3, categorizes every row and
inserts the transactions tagged with the source S3 key. A message is deleted only
after its rows are committed, so a failed import is retried on redelivery.

The queue receives two kinds of message for the same upload: the native S3 event
notification (``Records[0].s3.object.key``) and the direct ``{s3_key,
account_id}`` message the API sends as a fallback. Importing a key is idempotent,
so whichever arrives second inserts nothing.
"""

import asyncio
import csv
import io
import json
import urllib.parse
from datetime import date
from decimal import Decimal, InvalidOperation

from botocore.client import BaseClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import cloud
from app.categorizer import categorize
from app.config import settings
from app.db import SessionLocal
from app.models import Account, Transaction

CSV_COLUMNS = ("date", "description", "amount")
MONEY = Decimal("0.01")
POLL_WAIT_SECONDS = 20


class CsvImportError(ValueError):
    """The uploaded CSV cannot be parsed."""


def parse_csv(csv_text: str) -> list[tuple[date, str, Decimal]]:
    """Rows of ``date,description,amount``. Amounts keep their sign: negative is a debit."""
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    if reader.fieldnames is None:
        raise CsvImportError("CSV is empty")
    fieldnames = [name.strip().lower() for name in reader.fieldnames]
    missing = [column for column in CSV_COLUMNS if column not in fieldnames]
    if missing:
        raise CsvImportError(f"CSV is missing columns: {', '.join(missing)}")

    rows: list[tuple[date, str, Decimal]] = []
    for line, raw in enumerate(reader, start=2):
        # DictReader pads short rows with None and collects extra columns under a None key.
        values = {
            (key or "").strip().lower(): value.strip() if isinstance(value, str) else ""
            for key, value in raw.items()
        }
        if not any(values.values()):
            continue  # blank line
        try:
            row_date = date.fromisoformat(values["date"])
            amount = Decimal(values["amount"])
        except (ValueError, InvalidOperation) as exc:
            raise CsvImportError(f"line {line}: {exc}") from exc
        if not amount.is_finite():
            raise CsvImportError(f"line {line}: amount must be a number")
        if not values["description"]:
            raise CsvImportError(f"line {line}: description is empty")
        rows.append((row_date, values["description"], amount))
    return rows


def parse_sqs_body(body: str) -> tuple[str, int] | None:
    """``(s3_key, account_id)`` of an import message, or None if it imports nothing.

    Both payloads the import queue sees are handled: the native S3 event
    notification, whose account ID is the ``imports/<account_id>/...`` key
    segment, and the direct ``{"s3_key", "account_id"}`` message the API sends.
    The ``s3:TestEvent`` floci posts when the notification is configured carries
    neither and returns None.
    """
    payload = json.loads(body)
    if not isinstance(payload, dict):
        return None
    if "Records" not in payload:
        if "s3_key" not in payload:
            return None
        return str(payload["s3_key"]), int(payload["account_id"])

    for record in payload["Records"]:
        key = urllib.parse.unquote(record.get("s3", {}).get("object", {}).get("key") or "")
        parts = key.split("/")
        if len(parts) >= 3 and parts[0] == "imports" and parts[1].isdigit():
            return key, int(parts[1])
    return None


async def process_import(
    session: AsyncSession, csv_text: str, account_id: int, s3_key: str
) -> int:
    """Store one imported CSV. Returns the number of transactions inserted.

    Idempotent: a key that is already stored inserts nothing, so the S3
    notification and the direct message for the same upload never duplicate rows.
    """
    if await session.get(Account, account_id) is None:
        raise ValueError(f"unknown account_id {account_id}")
    imported = await session.scalar(
        select(Transaction.id).where(Transaction.source_s3_key == s3_key).limit(1)
    )
    if imported is not None:
        return 0

    transactions = []
    for row_date, description, amount in parse_csv(csv_text):
        categorization = categorize(description)
        transactions.append(
            Transaction(
                account_id=account_id,
                date=row_date,
                merchant=categorization.merchant,
                raw_description=description[:255],
                category=categorization.category,
                amount=abs(amount).quantize(MONEY),
                tx_type="debit" if amount < 0 else "credit",
                is_recurring=categorization.is_recurring,
                source_s3_key=s3_key,
            )
        )
    session.add_all(transactions)
    await session.commit()
    return len(transactions)


async def run_once(sqs: BaseClient, s3: BaseClient, queue_url: str) -> int:
    """Long-poll one message and import it. Returns rows inserted, 0 when the queue is idle."""
    response = sqs.receive_message(
        QueueUrl=queue_url, MaxNumberOfMessages=1, WaitTimeSeconds=POLL_WAIT_SECONDS
    )
    messages = response.get("Messages", [])
    if not messages:
        return 0

    message = messages[0]
    parsed = parse_sqs_body(message["Body"])
    if parsed is None:  # nothing to import (e.g. the S3 test event): drop the message
        sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=message["ReceiptHandle"])
        return 0

    s3_key, account_id = parsed
    body = s3.get_object(Bucket=settings.s3_upload_bucket, Key=s3_key)["Body"].read()
    async with SessionLocal() as session:
        inserted = await process_import(session, body.decode("utf-8-sig"), account_id, s3_key)
    sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=message["ReceiptHandle"])
    return inserted


async def main() -> None:
    sqs = cloud.sqs_client()
    s3 = cloud.s3_client()
    queue_url = cloud.queue_url(sqs)
    while True:
        try:
            inserted = await run_once(sqs, s3, queue_url)
            if inserted:
                print(f"imported {inserted} transactions")
        except Exception as exc:  # keep polling; the message stays queued for redelivery
            print(f"import failed: {exc}")
            await asyncio.sleep(5)


if __name__ == "__main__":
    asyncio.run(main())
