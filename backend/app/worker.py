"""CSV import worker. Run with ``python -m app.worker``.

Long-polls the import queue, downloads the CSV from S3, categorizes every row and
inserts the transactions tagged with the source S3 key. A message is deleted only
after its rows are committed, so a failed import is retried on redelivery.
"""

import asyncio
import csv
import io
import json
from datetime import date
from decimal import Decimal, InvalidOperation

from botocore.client import BaseClient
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


async def process_import(
    session: AsyncSession, csv_text: str, account_id: int, s3_key: str
) -> int:
    """Store one imported CSV. Returns the number of transactions inserted."""
    if await session.get(Account, account_id) is None:
        raise ValueError(f"unknown account_id {account_id}")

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
        QueueUrl=queue_url, max_number_of_messages=1, wait_time_seconds=POLL_WAIT_SECONDS
    )
    messages = response.get("Messages", [])
    if not messages:
        return 0

    message = messages[0]
    payload = json.loads(message["Body"])
    s3_key = str(payload["s3_key"])
    account_id = int(payload["account_id"])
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
