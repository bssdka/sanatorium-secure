"""Назначения процедур, сеансы и лечебные диеты."""

from datetime import date, datetime, time, timedelta, timezone
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security.keys import pii_cipher
from app.models.booking import Booking
from app.models.medical import (
    Diet,
    DietAssignment,
    Prescription,
    PrescriptionStatus,
    Procedure,
    ProcedureSession,
    SessionStatus,
)
from app.models.user import User


class MedicalError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _encrypt(value: str | None, table: str, column: str, record_id) -> bytes | None:
    if value is None:
        return None
    return pii_cipher().encrypt(value, table=table, column=column, record_id=record_id)


def decrypt(blob: bytes | None, table: str, column: str, record_id) -> str | None:
    if not blob:
        return None
    return pii_cipher().decrypt(blob, table=table, column=column, record_id=record_id)


def list_procedures(db: Session) -> list[Procedure]:
    stmt = select(Procedure).where(Procedure.is_active.is_(True)).order_by(Procedure.id)
    return list(db.scalars(stmt))


def list_prescriptions(db: Session, user: User, limit: int = 50) -> list[Prescription]:
    stmt = select(Prescription).order_by(Prescription.created_at.desc()).limit(limit)
    if user.role.code == "client":
        stmt = stmt.where(Prescription.client_id == user.id)
    return list(db.scalars(stmt).unique())


def get_prescription(db: Session, user: User, prescription_id) -> Prescription:
    stmt = select(Prescription).where(Prescription.id == prescription_id)
    if user.role.code == "client":
        stmt = stmt.where(Prescription.client_id == user.id)
    prescription = db.scalar(stmt)
    if prescription is None:
        raise MedicalError("prescription not found", 404)
    return prescription


def create_prescription(db: Session, doctor: User, data) -> Prescription:
    booking = db.get(Booking, data.booking_id)
    if booking is None:
        raise MedicalError("booking not found", 404)

    procedure = db.get(Procedure, data.procedure_id)
    if procedure is None or not procedure.is_active:
        raise MedicalError("procedure not found", 404)

    start = data.valid_from or booking.check_in
    prescription_id = uuid4()

    prescription = Prescription(
        id=prescription_id,
        booking_id=booking.id,
        client_id=booking.client_id,
        procedure_id=procedure.id,
        doctor_id=doctor.id,
        diagnosis_enc=_encrypt(data.diagnosis, "med.prescriptions", "diagnosis", prescription_id),
        notes_enc=_encrypt(data.notes, "med.prescriptions", "notes", prescription_id),
        sessions_planned=data.sessions_planned,
        status=PrescriptionStatus.SCHEDULED,
        valid_from=start,
        valid_to=data.valid_to,
    )
    db.add(prescription)
    db.flush()

    for index in range(data.sessions_planned):
        day = start + timedelta(days=index)
        db.add(
            ProcedureSession(
                prescription_id=prescription_id,
                scheduled_at=datetime.combine(day, time(9, 0), tzinfo=timezone.utc),
                cabinet=data.cabinet,
                status=SessionStatus.PLANNED,
            )
        )

    db.commit()
    db.refresh(prescription)
    return prescription


def complete_session(
    db: Session, staff: User, session_id, comment: str | None = None
) -> ProcedureSession:
    session = db.get(ProcedureSession, session_id)
    if session is None:
        raise MedicalError("session not found", 404)
    if session.status != SessionStatus.PLANNED:
        raise MedicalError("session is already processed", 409)

    session.status = SessionStatus.DONE
    session.performed_at = datetime.now(timezone.utc)
    session.performed_by = staff.id
    session.comment_enc = _encrypt(
        comment, "med.procedure_sessions", "comment", session.id
    )

    total = db.scalar(
        select(func.count())
        .select_from(ProcedureSession)
        .where(ProcedureSession.prescription_id == session.prescription_id)
    )
    done = db.scalar(
        select(func.count())
        .select_from(ProcedureSession)
        .where(
            ProcedureSession.prescription_id == session.prescription_id,
            ProcedureSession.status == SessionStatus.DONE,
        )
    )

    prescription = db.get(Prescription, session.prescription_id)
    if prescription is not None:
        prescription.status = (
            PrescriptionStatus.COMPLETED
            if done == total
            else PrescriptionStatus.IN_PROGRESS
        )

    db.commit()
    db.refresh(session)
    return session


def list_diets(db: Session) -> list[Diet]:
    return list(db.scalars(select(Diet).order_by(Diet.id)))


def list_diet_assignments(db: Session, user: User, limit: int = 100) -> list[DietAssignment]:
    stmt = (
        select(DietAssignment)
        .join(Booking, Booking.id == DietAssignment.booking_id)
        .order_by(DietAssignment.created_at.desc())
        .limit(limit)
    )
    if user.role.code == "client":
        stmt = stmt.where(Booking.client_id == user.id)
    return list(db.scalars(stmt).unique())


def assign_diet(db: Session, doctor: User, data) -> DietAssignment:
    booking = db.get(Booking, data.booking_id)
    if booking is None:
        raise MedicalError("booking not found", 404)

    diet = db.get(Diet, data.diet_id)
    if diet is None:
        raise MedicalError("diet not found", 404)

    assignment_id = uuid4()
    assignment = DietAssignment(
        id=assignment_id,
        booking_id=booking.id,
        diet_id=diet.id,
        assigned_by=doctor.id,
        valid_from=data.valid_from or booking.check_in,
        valid_to=data.valid_to,
        notes_enc=_encrypt(data.notes, "med.diet_assignments", "notes", assignment_id),
    )
    db.add(assignment)
    db.commit()
    db.refresh(assignment)
    return assignment
