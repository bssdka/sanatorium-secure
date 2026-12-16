"""Схемы запросов и ответов для бронирований."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

MAX_NIGHTS = 90


class BookingCreate(BaseModel):
    room_id: int = Field(gt=0)
    check_in: date
    check_out: date
    adults: int = Field(default=1, ge=1, le=6)
    children: int = Field(default=0, ge=0, le=6)
    notes: str | None = Field(default=None, max_length=500)
    # заполняется только сотрудником ресепшн при оформлении брони на клиента
    client_id: UUID | None = None

    @model_validator(mode="after")
    def check_period(self) -> "BookingCreate":
        if self.check_out <= self.check_in:
            raise ValueError("check_out must be after check_in")
        if (self.check_out - self.check_in).days > MAX_NIGHTS:
            raise ValueError(f"stay cannot exceed {MAX_NIGHTS} nights")
        return self


class BookingUpdate(BaseModel):
    room_id: int | None = Field(default=None, gt=0)
    check_in: date | None = None
    check_out: date | None = None
    adults: int | None = Field(default=None, ge=1, le=6)
    children: int | None = Field(default=None, ge=0, le=6)
    notes: str | None = Field(default=None, max_length=500)


class BookingOut(BaseModel):
    id: UUID
    client_id: UUID
    room_id: int
    room_number: str
    category: str
    check_in: date
    check_out: date
    nights: int
    adults: int
    children: int
    status: str
    notes: str | None
    total_price: Decimal | None
    created_at: datetime
