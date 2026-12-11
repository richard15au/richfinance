from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Budget
from app.schemas import BudgetOut

router = APIRouter(prefix="/api/budgets", tags=["budgets"])

MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"


@router.get("", response_model=list[BudgetOut])
async def list_budgets(
    month: str | None = Query(None, pattern=MONTH_PATTERN, description="YYYY-MM, defaults to current month"),
    session: AsyncSession = Depends(get_session),
) -> list[Budget]:
    target = month or date.today().strftime("%Y-%m")
    result = await session.scalars(
        select(Budget).where(Budget.month == target).order_by(Budget.category)
    )
    return list(result.all())
