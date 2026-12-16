"""Эндпоинты бронирования."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import client_ip, current_user
from app.core.security.audit import log_event
from app.db.session import get_db
from app.models.booking import Booking
from app.models.user import User
from app.schemas.booking import BookingCreate, BookingOut, BookingUpdate
from app.services import booking as svc

router = APIRouter(prefix="/bookings", tags=["bookings"])


def _reader(user: User = Depends(current_user)) -> User:
    """Читать брони могут клиент (только свои) и сотрудник любого профиля."""
    if user.role.code in ("client", "employee"):
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")


def _manager(user: User = Depends(current_user)) -> User:
    """Создавать, изменять и отменять — клиент или сотрудник ресепшн."""
    if user.role.code == "client":
        return user
    if user.role.code == "employee" and user.employee_scope == "reception":
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")


def _out(db: Session, booking: Booking) -> BookingOut:
    return BookingOut(
        id=booking.id,
        client_id=booking.client_id,
        room_id=booking.room_id,
        room_number=booking.room.number,
        category=booking.room.category.name,
        check_in=booking.check_in,
        check_out=booking.check_out,
        nights=(booking.check_out - booking.check_in).days,
        adults=booking.adults,
        children=booking.children,
        status=booking.status.value,
        notes=svc.decrypt_notes(booking),
        total_price=svc.estimate_price(db, booking.room_id, booking.check_in, booking.check_out),
        created_at=booking.created_at,
    )


def _fail(exc: svc.BookingError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("", response_model=list[BookingOut])
def list_bookings(
    db: Session = Depends(get_db),
    user: User = Depends(_reader),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[BookingOut]:
    try:
        items = svc.list_bookings(db, user, status_filter, limit, offset)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "unknown status") from exc
    return [_out(db, booking) for booking in items]


@router.get("/{booking_id}", response_model=BookingOut)
def get_booking(
    booking_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(_reader),
) -> BookingOut:
    try:
        booking = svc.get_booking(db, user, booking_id)
    except svc.BookingError as exc:
        raise _fail(exc)
    return _out(db, booking)


@router.post("", response_model=BookingOut, status_code=status.HTTP_201_CREATED)
def create_booking(
    payload: BookingCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_manager),
) -> BookingOut:
    try:
        booking = svc.create_booking(db, user, payload)
    except svc.BookingError as exc:
        raise _fail(exc)

    log_event(
        db,
        action="booking.create",
        actor_user_id=user.id,
        actor_role=user.role.code,
        entity_schema="core",
        entity_table="bookings",
        entity_id=str(booking.id),
        ip=client_ip(request),
        details={"room_id": booking.room_id},
    )
    db.commit()
    return _out(db, booking)


@router.patch("/{booking_id}", response_model=BookingOut)
def update_booking(
    booking_id: UUID,
    payload: BookingUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_manager),
) -> BookingOut:
    try:
        booking = svc.update_booking(db, user, booking_id, payload)
    except svc.BookingError as exc:
        raise _fail(exc)

    log_event(
        db,
        action="booking.update",
        actor_user_id=user.id,
        actor_role=user.role.code,
        entity_schema="core",
        entity_table="bookings",
        entity_id=str(booking.id),
        ip=client_ip(request),
        details={"fields": sorted(payload.model_fields_set)},
    )
    db.commit()
    return _out(db, booking)


@router.post("/{booking_id}/cancel", response_model=BookingOut)
def cancel_booking(
    booking_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_manager),
) -> BookingOut:
    try:
        booking = svc.cancel_booking(db, user, booking_id)
    except svc.BookingError as exc:
        raise _fail(exc)

    log_event(
        db,
        action="booking.cancel",
        actor_user_id=user.id,
        actor_role=user.role.code,
        entity_schema="core",
        entity_table="bookings",
        entity_id=str(booking.id),
        ip=client_ip(request),
    )
    db.commit()
    return _out(db, booking)
