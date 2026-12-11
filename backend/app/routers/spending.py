from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Transaction
from app.schemas import SpendingOut

router = APIRouter(prefix="/api/spending", tags=["spending"])


@router.get("/by-category", response_model=list[SpendingOut])
async def spending_by_category(
    start: date | None = None,
    end: date | None = None,
    session: AsyncSession = Depends(get_session),
) -> list[SpendingOut]:
    """Total debit spend per category, largest first. Credits (income, transfers in) excluded."""
    stmt = select(
        Transaction.category.label("category"),
        func.sum(Transaction.amount).label("total"),
    ).where(Transaction.tx_type == "debit")
    if start is not None:
        stmt = stmt.where(Transaction.date >= start)
    if end is not None:
        stmt = stmt.where(Transaction.date <= end)
    stmt = stmt.group_by(Transaction.category).order_by(func.sum(Transaction.amount).desc())
    rows = (await session.execute(stmt)).all()
    return [SpendingOut(category=row.category, total=float(row.total)) for row in rows]
