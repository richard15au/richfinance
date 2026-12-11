from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict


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
