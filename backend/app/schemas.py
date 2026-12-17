from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    account_type: Literal["checking", "savings", "credit"]
    currency: str
    balance: float


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    date: date
    merchant: str
    raw_description: str
    category: str
    amount: float
    tx_type: Literal["debit", "credit"]
    is_recurring: bool


class SpendingOut(BaseModel):
    category: str
    total: float


class BudgetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    category: str
    monthly_limit: float
    month: str


class ImportAccepted(BaseModel):
    s3_key: str


class MonthlyReportIn(BaseModel):
    month: str = Field(pattern=MONTH_PATTERN)


class ArchivedReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: str
    month: str
    blob_name: str
    container: str
    summary: dict[str, Any]
    created_at: datetime
