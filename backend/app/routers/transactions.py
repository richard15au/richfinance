from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Transaction
from app.schemas import TransactionOut

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


@router.get("", response_model=list[TransactionOut])
async def list_transactions(
    account_id: int | None = None,
    start: date | None = None,
    end: date | None = None,
    category: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> list[Transaction]:
    stmt: Select[tuple[Transaction]] = select(Transaction)
    if account_id is not None:
        stmt = stmt.where(Transaction.account_id == account_id)
    if start is not None:
        stmt = stmt.where(Transaction.date >= start)
    if end is not None:
        stmt = stmt.where(Transaction.date <= end)
    if category is not None:
        stmt = stmt.where(Transaction.category == category)
    stmt = stmt.order_by(Transaction.date.desc(), Transaction.id.desc())
    result = await session.scalars(stmt)
    return list(result.all())
