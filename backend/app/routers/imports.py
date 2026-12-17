"""CSV import: validate the upload, park it in S3 and queue it for ``app.worker``."""

import json
import uuid

from botocore.client import BaseClient
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app import cloud
from app.config import settings
from app.db import get_session
from app.models import Account
from app.schemas import ImportAccepted

router = APIRouter(prefix="/api/transactions", tags=["transactions"])

MAX_CSV_BYTES = 1_000_000
ALLOWED_CONTENT_TYPES = {"text/csv", "application/csv", "application/vnd.ms-excel"}


@router.post("/import-csv", response_model=ImportAccepted, status_code=status.HTTP_202_ACCEPTED)
async def import_csv(
    file: UploadFile = File(..., description="CSV with columns date,description,amount"),
    account_id: int | None = Form(None),
    account_id_query: int | None = Query(None, alias="account_id"),
    session: AsyncSession = Depends(get_session),
    s3: BaseClient = Depends(cloud.s3_client),
    sqs: BaseClient = Depends(cloud.sqs_client),
) -> ImportAccepted:
    """Accepted for processing: the worker parses the CSV and inserts the rows."""
    target_account_id = account_id if account_id is not None else account_id_query
    if target_account_id is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "account_id is required")
    if await session.get(Account, target_account_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown account_id {target_account_id}")
    if file.content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"expected a CSV file, got {file.content_type!r}",
        )

    data = await file.read(MAX_CSV_BYTES + 1)
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "CSV file is empty")
    if len(data) > MAX_CSV_BYTES:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"CSV file exceeds {MAX_CSV_BYTES} bytes"
        )

    # The key carries the account ID: the S3 -> SQS notification only forwards the key.
    s3_key = f"imports/{target_account_id}/{uuid.uuid4()}.csv"
    s3.put_object(
        Bucket=settings.s3_upload_bucket,
        Key=s3_key,
        Body=data,
        ContentType="text/csv",
        Metadata={"account_id": str(target_account_id)},
    )
    # Queued directly as well: the S3 notification may not be configured, and
    # process_import skips rows whose source_s3_key is already stored.
    sqs.send_message(
        QueueUrl=cloud.queue_url(sqs),
        MessageBody=json.dumps({"s3_key": s3_key, "account_id": target_account_id}),
    )
    return ImportAccepted(s3_key=s3_key)
