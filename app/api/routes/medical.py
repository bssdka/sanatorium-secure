"""Процедуры и назначения."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import client_ip, current_user
from app.core.security.audit import log_event
from app.db.session import get_db
from app.models.medical import Prescription, ProcedureSession
from app.models.user import User
from app.schemas.medical import (
    PrescriptionCreate,
    PrescriptionOut,
    ProcedureOut,
    SessionComplete,
    SessionOut,
)
from app.services import medical as svc

router = APIRouter(tags=["medical"])


def _medical_staff(user: User = Depends(current_user)) -> User:
    if user.role.code == "employee" and user.employee_scope == "medical":
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")


def _prescription_reader(user: User = Depends(current_user)) -> User:
    if user.role.code == "client":
        return user
    if user.role.code == "employee" and user.employee_scope == "medical":
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")


def _session_out(session: ProcedureSession) -> SessionOut:
    return SessionOut(
        id=session.id,
        scheduled_at=session.scheduled_at,
        cabinet=session.cabinet,
        status=session.status.value,
        performed_at=session.performed_at,
    )


def _out(prescription: Prescription) -> PrescriptionOut:
    return PrescriptionOut(
        id=prescription.id,
        booking_id=prescription.booking_id,
        client_id=prescription.client_id,
        procedure_id=prescription.procedure_id,
        procedure_name=prescription.procedure.name,
        category=prescription.procedure.category,
        doctor_id=prescription.doctor_id,
        diagnosis=svc.decrypt(
            prescription.diagnosis_enc, "med.prescriptions", "diagnosis", prescription.id
        ),
        notes=svc.decrypt(prescription.notes_enc, "med.prescriptions", "notes", prescription.id),
        sessions_planned=prescription.sessions_planned,
        status=prescription.status.value,
        valid_from=prescription.valid_from,
        valid_to=prescription.valid_to,
        created_at=prescription.created_at,
        sessions=[_session_out(item) for item in prescription.sessions],
    )


@router.get("/procedures", response_model=list[ProcedureOut], tags=["catalog"])
def list_procedures(db: Session = Depends(get_db)) -> list[ProcedureOut]:
    return [
        ProcedureOut(
            id=item.id,
            code=item.code,
            name=item.name,
            category=item.category,
            duration_min=item.duration_min,
            description=item.description,
        )
        for item in svc.list_procedures(db)
    ]


@router.get("/prescriptions", response_model=list[PrescriptionOut])
def list_prescriptions(
    db: Session = Depends(get_db),
    user: User = Depends(_prescription_reader),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[PrescriptionOut]:
    return [_out(item) for item in svc.list_prescriptions(db, user, limit)]


@router.get("/prescriptions/{prescription_id}", response_model=PrescriptionOut)
def get_prescription(
    prescription_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(_prescription_reader),
) -> PrescriptionOut:
    try:
        prescription = svc.get_prescription(db, user, prescription_id)
    except svc.MedicalError as exc:
        raise HTTPException(exc.status_code, exc.message) from exc
    return _out(prescription)


@router.post("/prescriptions", response_model=PrescriptionOut, status_code=status.HTTP_201_CREATED)
def create_prescription(
    payload: PrescriptionCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_medical_staff),
) -> PrescriptionOut:
    try:
        prescription = svc.create_prescription(db, user, payload)
    except svc.MedicalError as exc:
        raise HTTPException(exc.status_code, exc.message) from exc

    log_event(
        db,
        action="prescription.create",
        actor_user_id=user.id,
        actor_role="employee",
        entity_schema="med",
        entity_table="prescriptions",
        entity_id=str(prescription.id),
        ip=client_ip(request),
        details={"procedure_id": prescription.procedure_id},
    )
    db.commit()
    return _out(prescription)


@router.post("/procedure-sessions/{session_id}/complete", response_model=PrescriptionOut)
def complete_session(
    session_id: UUID,
    request: Request,
    payload: SessionComplete | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(_medical_staff),
) -> PrescriptionOut:
    try:
        session = svc.complete_session(
            db, user, session_id, payload.comment if payload else None
        )
        prescription = svc.get_prescription(db, user, session.prescription_id)
    except svc.MedicalError as exc:
        raise HTTPException(exc.status_code, exc.message) from exc

    log_event(
        db,
        action="procedure_session.complete",
        actor_user_id=user.id,
        actor_role="employee",
        entity_schema="med",
        entity_table="procedure_sessions",
        entity_id=str(session.id),
        ip=client_ip(request),
    )
    db.commit()
    return _out(prescription)
