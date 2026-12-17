"""Alerts: scan the demo user's data for anomalies, list them and mark them read."""

import json
import logging
from datetime import date, datetime, timezone

from azure.storage.blob import BlobServiceClient
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app import alerts_engine, cloud
from app.db import get_session
from app.models import Alert
from app.seed import DEMO_USER_ID

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    alert_type: str
    title: str
    details: str
    is_read: bool
    created_at: datetime


def _audit_snapshot(alerts: list[Alert], today: date) -> tuple[str, dict]:
    """Blob name and body of the anomaly audit snapshot of one scan."""
    generated_at = datetime.now(timezone.utc)
    snapshot = {
        "user_id": DEMO_USER_ID,
        "generated_at": generated_at.isoformat(),
        "month": today.strftime("%Y-%m"),
        "alerts": [
            {
                "id": alert.id,
                "alert_type": alert.alert_type,
                "title": alert.title,
                "details": alert.details,
                "is_read": alert.is_read,
            }
            for alert in alerts
        ],
    }
    return f"audit/{DEMO_USER_ID}/{generated_at:%Y%m%dT%H%M%SZ}.json", snapshot


@router.post("/scan", response_model=list[AlertOut])
async def scan_alerts(
    session: AsyncSession = Depends(get_session),
    blob_service: BlobServiceClient = Depends(cloud.blob_client),
) -> list[Alert]:
    """Run every rule for the demo user, store the new alerts, audit-snapshot the result."""
    today = date.today()
    alerts = await alerts_engine.run_scan(session, DEMO_USER_ID, today)
    name, snapshot = _audit_snapshot(alerts, today)
    try:
        container = cloud.reports_container(blob_service)
        container.upload_blob(
            name=name, data=json.dumps(snapshot, indent=2).encode("utf-8"), overwrite=True
        )
    except Exception:  # the alerts are stored already: an audit upload must not fail the scan
        logger.warning("could not upload the alert audit snapshot %s", name, exc_info=True)
    return alerts


@router.get("", response_model=list[AlertOut])
async def list_alerts(
    unread: bool = Query(False, description="only alerts that are still unread"),
    session: AsyncSession = Depends(get_session),
) -> list[Alert]:
    return await alerts_engine.list_alerts(session, DEMO_USER_ID, unread_only=unread)


@router.post("/{alert_id}/read", response_model=AlertOut)
async def read_alert(alert_id: int, session: AsyncSession = Depends(get_session)) -> Alert:
    alert = await alerts_engine.mark_read(session, DEMO_USER_ID, alert_id)
    if alert is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "alert not found")
    return alert
