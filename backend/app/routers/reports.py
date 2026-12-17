"""Monthly reports: SQL cashflow summary + anomalies, archived to Azure Blob."""

import json
from datetime import date
from decimal import Decimal

from azure.core.exceptions import ResourceNotFoundError
from azure.storage.blob import BlobServiceClient
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import cloud
from app.config import settings
from app.db import get_session
from app.models import Account, ArchivedReport, Transaction
from app.schemas import ArchivedReportOut, MonthlyReportIn
from app.seed import DEMO_USER_ID

router = APIRouter(prefix="/api/reports", tags=["reports"])

# A category spending more than 30% above its previous-three-months average is an anomaly.
ANOMALY_MONTHS = 3
ANOMALY_FACTOR = Decimal("1.3")


def _month_start(year: int, month: int, offset: int = 0) -> date:
    index = year * 12 + month - 1 + offset
    year, month = divmod(index, 12)
    return date(year, month + 1, 1)


async def build_monthly_summary(session: AsyncSession, month: str) -> dict:
    """Cashflow totals, per-category spend and spending spikes for one ``YYYY-MM`` month."""
    year, month_number = (int(part) for part in month.split("-"))
    start = _month_start(year, month_number)
    end = _month_start(year, month_number, 1)

    rows = (
        await session.execute(
            select(Transaction.tx_type, Transaction.category, func.sum(Transaction.amount))
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Account.user_id == DEMO_USER_ID,
                Transaction.date >= start,
                Transaction.date < end,
            )
            .group_by(Transaction.tx_type, Transaction.category)
        )
    ).all()
    spending_by_category = {
        category: total for tx_type, category, total in rows if tx_type == "debit"
    }
    income = sum((total for tx_type, _, total in rows if tx_type == "credit"), Decimal("0"))
    spending = sum(spending_by_category.values(), Decimal("0"))

    previous_rows = (
        await session.execute(
            select(Transaction.category, func.sum(Transaction.amount))
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Account.user_id == DEMO_USER_ID,
                Transaction.tx_type == "debit",
                Transaction.date >= _month_start(year, month_number, -ANOMALY_MONTHS),
                Transaction.date < start,
            )
            .group_by(Transaction.category)
        )
    ).all()
    previous_totals = {category: total for category, total in previous_rows}

    anomalies = []
    for category, total in spending_by_category.items():
        average = previous_totals.get(category, Decimal("0")) / ANOMALY_MONTHS
        if average > 0 and total > average * ANOMALY_FACTOR:
            anomalies.append(
                {
                    "category": category,
                    "total": float(total),
                    "average": round(float(average), 2),
                    "increase_pct": round(float(total / average - 1) * 100, 1),
                }
            )
    anomalies.sort(key=lambda anomaly: anomaly["increase_pct"], reverse=True)

    return {
        "month": month,
        "income": float(income),
        "spending": float(spending),
        "net": float(income - spending),
        "by_category": [
            {"category": category, "total": float(total)}
            for category, total in sorted(
                spending_by_category.items(), key=lambda item: item[1], reverse=True
            )
        ],
        "anomalies": anomalies,
    }


@router.post("/generate-monthly", response_model=ArchivedReportOut)
async def generate_monthly(
    payload: MonthlyReportIn,
    session: AsyncSession = Depends(get_session),
    blob_service: BlobServiceClient = Depends(cloud.blob_client),
) -> ArchivedReport:
    """Build the report, archive it as ``reports/<user>/<month>.json`` and remember it."""
    summary = await build_monthly_summary(session, payload.month)
    blob_name = f"reports/{DEMO_USER_ID}/{payload.month}.json"
    container = cloud.reports_container(blob_service)
    container.upload_blob(
        name=blob_name, data=json.dumps(summary, indent=2).encode("utf-8"), overwrite=True
    )

    report = ArchivedReport(
        user_id=DEMO_USER_ID,
        month=payload.month,
        blob_name=blob_name,
        container=settings.azure_reports_container,
        summary=summary,
    )
    session.add(report)
    await session.commit()
    await session.refresh(report)
    return report


@router.get("", response_model=list[ArchivedReportOut])
async def list_reports(session: AsyncSession = Depends(get_session)) -> list[ArchivedReport]:
    result = await session.scalars(
        select(ArchivedReport).order_by(ArchivedReport.created_at.desc(), ArchivedReport.id.desc())
    )
    return list(result.all())


@router.get("/{report_id}/download")
async def download_report(
    report_id: int,
    session: AsyncSession = Depends(get_session),
    blob_service: BlobServiceClient = Depends(cloud.blob_client),
) -> Response:
    report = await session.get(ArchivedReport, report_id)
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "report not found")
    container = blob_service.get_container_client(report.container)
    try:
        payload = container.download_blob(report.blob_name).readall()
    except ResourceNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "archived report file is missing") from exc
    return Response(
        content=payload,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="richfinance-{report.month}.json"'
        },
    )
