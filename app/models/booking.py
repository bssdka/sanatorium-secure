"""Номерной фонд и бронирования (схема core)."""

import enum
import uuid
from datetime import date, datetime

from sqlalchemy import Date, Enum as SAEnum, ForeignKey, Integer, LargeBinary, SmallInteger, Text, text
from sqlalchemy.dialects.postgresql import TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class RoomStatus(str, enum.Enum):
    AVAILABLE = "available"
    MAINTENANCE = "maintenance"
    OUT_OF_SERVICE = "out_of_service"


class BookingStatus(str, enum.Enum):
    DRAFT = "draft"
    AWAITING_PAYMENT = "awaiting_payment"
    CONFIRMED = "confirmed"
    CHECKED_IN = "checked_in"
    CHECKED_OUT = "checked_out"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"


class RoomCategory(Base):
    __tablename__ = "room_categories"
    __table_args__ = {"schema": "core"}

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    code: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    capacity: Mapped[int] = mapped_column(SmallInteger)
    description: Mapped[str | None] = mapped_column(Text)


class Room(Base):
    __tablename__ = "rooms"
    __table_args__ = {"schema": "core"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("core.room_categories.id"))
    number: Mapped[str] = mapped_column(Text)
    floor: Mapped[int | None] = mapped_column(SmallInteger)
    building: Mapped[str] = mapped_column(Text)
    status: Mapped[RoomStatus] = mapped_column(
        SAEnum(
            RoomStatus,
            name="room_status",
            schema="core",
            create_type=False,
            values_callable=lambda item: [member.value for member in item],
        ),
        server_default=text("'available'::core.room_status"),
    )

    category: Mapped[RoomCategory] = relationship(lazy="joined")


class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = {"schema": "core"}

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("core.users.id")
    )
    room_id: Mapped[int] = mapped_column(Integer, ForeignKey("core.rooms.id"))
    check_in: Mapped[date] = mapped_column(Date)
    check_out: Mapped[date] = mapped_column(Date)
    adults: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    children: Mapped[int] = mapped_column(SmallInteger, server_default=text("0"))

    status: Mapped[BookingStatus] = mapped_column(
        SAEnum(
            BookingStatus,
            name="booking_status",
            schema="core",
            create_type=False,
            values_callable=lambda item: [member.value for member in item],
        ),
        server_default=text("'draft'::core.booking_status"),
    )
    notes_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    key_version: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))

    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("now()")
    )

    room: Mapped[Room] = relationship(lazy="joined")
