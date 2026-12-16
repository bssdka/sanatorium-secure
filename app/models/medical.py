"""Назначения процедур, сеансы и лечебные диеты (схема med)."""

import enum
import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    LargeBinary,
    SmallInteger,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class PrescriptionStatus(str, enum.Enum):
    PRESCRIBED = "prescribed"
    SCHEDULED = "scheduled"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    MISSED = "missed"


class SessionStatus(str, enum.Enum):
    PLANNED = "planned"
    DONE = "done"
    MISSED = "missed"
    CANCELLED = "cancelled"


class Procedure(Base):
    __tablename__ = "procedures"
    __table_args__ = {"schema": "med"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    duration_min: Mapped[int] = mapped_column(SmallInteger)
    description: Mapped[str | None] = mapped_column(Text)
    contraindications_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    key_version: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class Prescription(Base):
    __tablename__ = "prescriptions"
    __table_args__ = {"schema": "med"}

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    booking_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("core.bookings.id")
    )
    client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("core.users.id")
    )
    procedure_id: Mapped[int] = mapped_column(Integer, ForeignKey("med.procedures.id"))
    doctor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("core.users.id")
    )

    diagnosis_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    notes_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    sessions_planned: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    status: Mapped[PrescriptionStatus] = mapped_column(
        SAEnum(
            PrescriptionStatus,
            name="prescription_status",
            schema="med",
            create_type=False,
            values_callable=lambda item: [member.value for member in item],
        ),
        server_default=text("'prescribed'::med.prescription_status"),
    )
    valid_from: Mapped[date] = mapped_column(Date, server_default=text("current_date"))
    valid_to: Mapped[date | None] = mapped_column(Date)
    key_version: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("now()")
    )

    procedure: Mapped[Procedure] = relationship(lazy="joined")
    sessions: Mapped[list["ProcedureSession"]] = relationship(
        back_populates="prescription",
        lazy="selectin",
        order_by="ProcedureSession.scheduled_at",
    )


class ProcedureSession(Base):
    __tablename__ = "procedure_sessions"
    __table_args__ = {"schema": "med"}

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    prescription_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("med.prescriptions.id", ondelete="CASCADE"),
    )
    scheduled_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True))
    cabinet: Mapped[str | None] = mapped_column(Text)
    performed_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    performed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("core.users.id")
    )
    status: Mapped[SessionStatus] = mapped_column(
        SAEnum(
            SessionStatus,
            name="session_status",
            schema="med",
            create_type=False,
            values_callable=lambda item: [member.value for member in item],
        ),
        server_default=text("'planned'::med.session_status"),
    )
    comment_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    key_version: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))

    prescription: Mapped[Prescription] = relationship(back_populates="sessions")


class Diet(Base):
    __tablename__ = "diets"
    __table_args__ = {"schema": "med"}

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    code: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)


class DietAssignment(Base):
    __tablename__ = "diet_assignments"
    __table_args__ = {"schema": "med"}

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    booking_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("core.bookings.id")
    )
    diet_id: Mapped[int] = mapped_column(SmallInteger, ForeignKey("med.diets.id"))
    assigned_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("core.users.id")
    )
    valid_from: Mapped[date] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    notes_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    key_version: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("now()")
    )

    diet: Mapped[Diet] = relationship(lazy="joined")
