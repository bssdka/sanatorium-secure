"""Схема ответа по счёту."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel


class InvoiceOut(BaseModel):
    id: UUID
    number: str
    booking_id: UUID
    amount: Decimal
    currency: str
    status: str
    issued_at: datetime
    due_at: datetime | None
    paid_at: datetime | None
