"""Организация питания (схема catering)."""

import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class MealType(str, enum.Enum):
    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    AFTERNOON_SNACK = "afternoon_snack"
    DINNER = "dinner"


class OrderStatus(str, enum.Enum):
    PLANNED = "planned"
    SERVED = "served"
    CANCELLED = "cancelled"


class MenuItem(Base):
    __tablename__ = "menu_items"
    __table_args__ = {"schema": "catering"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    meal_type: Mapped[MealType] = mapped_column(
        SAEnum(
            MealType,
            name="meal_type",
            schema="catering",
            create_type=False,
            values_callable=lambda item: [member.value for member in item],
        )
    )
    calories: Mapped[int | None] = mapped_column(Integer)
    protein_g: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    fat_g: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    carbs_g: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    diet_tags: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class MealOrder(Base):
    __tablename__ = "meal_orders"
    __table_args__ = {"schema": "catering"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    booking_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("core.bookings.id")
    )
    served_on: Mapped[date] = mapped_column(Date)
    meal_type: Mapped[MealType] = mapped_column(
        SAEnum(
            MealType,
            name="meal_type",
            schema="catering",
            create_type=False,
            values_callable=lambda item: [member.value for member in item],
        )
    )
    menu_item_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("catering.menu_items.id")
    )
    portions: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    status: Mapped[OrderStatus] = mapped_column(
        SAEnum(
            OrderStatus,
            name="order_status",
            schema="catering",
            create_type=False,
            values_callable=lambda item: [member.value for member in item],
        ),
        server_default=text("'planned'::catering.order_status"),
    )
    served_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    comment: Mapped[str | None] = mapped_column(Text)

    menu_item: Mapped[MenuItem | None] = relationship(lazy="joined")
