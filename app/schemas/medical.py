"""Схемы запросов и ответов для процедур и питания."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field


class ProcedureOut(BaseModel):
    id: int
    code: str
    name: str
    category: str
    duration_min: int
    description: str | None


class PrescriptionCreate(BaseModel):
    booking_id: UUID
    procedure_id: int
    sessions_planned: int = Field(default=5, ge=1, le=60)
    valid_from: date | None = None
    valid_to: date | None = None
    diagnosis: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=500)
    cabinet: str | None = Field(default=None, max_length=50)


class SessionOut(BaseModel):
    id: UUID
    scheduled_at: datetime
    cabinet: str | None
    status: str
    performed_at: datetime | None


class PrescriptionOut(BaseModel):
    id: UUID
    booking_id: UUID
    client_id: UUID
    procedure_id: int
    procedure_name: str
    category: str
    doctor_id: UUID
    diagnosis: str | None
    notes: str | None
    sessions_planned: int
    status: str
    valid_from: date
    valid_to: date | None
    created_at: datetime
    sessions: list[SessionOut] = []


class SessionComplete(BaseModel):
    comment: str | None = Field(default=None, max_length=500)


class DietOut(BaseModel):
    id: int
    code: str
    name: str
    description: str | None


class DietAssignmentCreate(BaseModel):
    booking_id: UUID
    diet_id: int
    valid_from: date | None = None
    valid_to: date | None = None
    notes: str | None = Field(default=None, max_length=500)


class DietAssignmentOut(BaseModel):
    id: UUID
    booking_id: UUID
    diet_id: int
    diet_code: str
    diet_name: str
    valid_from: date
    valid_to: date | None
    notes: str | None


class MenuItemOut(BaseModel):
    id: int
    name: str
    meal_type: str
    calories: int | None
    protein_g: Decimal | None
    fat_g: Decimal | None
    carbs_g: Decimal | None
    diet_tags: list[str]


class MealOrderCreate(BaseModel):
    booking_id: UUID
    served_on: date
    meal_type: str
    menu_item_id: int
    portions: int = Field(default=1, ge=1, le=10)


class MealOrderOut(BaseModel):
    id: int
    booking_id: UUID
    served_on: date
    meal_type: str
    menu_item_id: int | None
    menu_item_name: str | None
    portions: int
    status: str
    served_at: datetime | None
