"""Бронирование: доступность номера, создание, изменение, отмена."""

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security.keys import pii_cipher
from app.models.booking import Booking, BookingStatus, Room, RoomStatus
from app.models.user import User

ACTIVE = (BookingStatus.AWAITING_PAYMENT, BookingStatus.CONFIRMED, BookingStatus.CHECKED_IN)
EDITABLE = (BookingStatus.DRAFT, BookingStatus.AWAITING_PAYMENT, BookingStatus.CONFIRMED)


class BookingError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _check_room(db: Session, room_id: int) -> Room:
    room = db.get(Room, room_id)
    if room is None:
        raise BookingError("room not found", 404)
    if room.status != RoomStatus.AVAILABLE:
        raise BookingError("room is not available", 409)
    return room


def _overlaps(
    db: Session, room_id: int, check_in: date, check_out: date, exclude_id: UUID | None = None
) -> bool:
    stmt = select(Booking.id).where(
        Booking.room_id == room_id,
        Booking.status.in_(ACTIVE),
        Booking.check_in < check_out,
        Booking.check_out > check_in,
    )
    if exclude_id is not None:
        stmt = stmt.where(Booking.id != exclude_id)
    return db.scalar(stmt) is not None


def estimate_price(db: Session, room_id: int, check_in: date, check_out: date) -> Decimal | None:
    """Стоимость проживания по сезонным тарифам; None, если тариф не задан."""
    nights = (check_out - check_in).days
    row = db.execute(
        text(
            """
            SELECT sum(r.price_per_night) AS total, count(DISTINCT g.day) AS covered
            FROM generate_series(CAST(:check_in AS date), CAST(:check_out AS date) - 1,
                                 interval '1 day') AS g(day)
            JOIN core.rooms rm ON rm.id = :room_id
            JOIN fin.room_rates r ON r.category_id = rm.category_id
                 AND g.day::date BETWEEN r.season_from AND r.season_to
            """
        ),
        {"check_in": check_in, "check_out": check_out, "room_id": room_id},
    ).mappings().one()
    if row["covered"] != nights:
        return None
    return row["total"]


def decrypt_notes(booking: Booking) -> str | None:
    if not booking.notes_enc:
        return None
    return pii_cipher().decrypt(
        booking.notes_enc, table="core.bookings", column="notes", record_id=booking.id
    )


def _encrypt_notes(booking_id: UUID, notes: str | None) -> bytes | None:
    if notes is None:
        return None
    return pii_cipher().encrypt(
        notes, table="core.bookings", column="notes", record_id=booking_id
    )


def get_booking(db: Session, user: User, booking_id: UUID) -> Booking:
    """Возвращает бронь; клиент видит только свои (иначе 404)."""
    stmt = select(Booking).where(Booking.id == booking_id)
    if user.role.code == "client":
        stmt = stmt.where(Booking.client_id == user.id)
    booking = db.scalar(stmt)
    if booking is None:
        raise BookingError("booking not found", 404)
    return booking


def list_bookings(
    db: Session,
    user: User,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[Booking]:
    stmt = select(Booking).order_by(Booking.created_at.desc()).limit(limit).offset(offset)
    if user.role.code == "client":
        stmt = stmt.where(Booking.client_id == user.id)
    if status is not None:
        stmt = stmt.where(Booking.status == BookingStatus(status))
    return list(db.scalars(stmt))


def create_booking(db: Session, user: User, data) -> Booking:
    if user.role.code == "employee":
        if data.client_id is None:
            raise BookingError("client_id is required for staff bookings", 422)
        client_id = data.client_id
    else:
        client_id = user.id

    _check_room(db, data.room_id)
    if _overlaps(db, data.room_id, data.check_in, data.check_out):
        raise BookingError("room is already booked for the selected dates", 409)

    booking_id = uuid4()
    booking = Booking(
        id=booking_id,
        client_id=client_id,
        room_id=data.room_id,
        check_in=data.check_in,
        check_out=data.check_out,
        adults=data.adults,
        children=data.children,
        status=BookingStatus.AWAITING_PAYMENT,
        notes_enc=_encrypt_notes(booking_id, data.notes),
    )
    db.add(booking)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise BookingError("room is already booked for the selected dates", 409) from exc
    db.refresh(booking)

    from app.services import billing

    billing.create_invoice_for_booking(db, booking)
    return booking


def update_booking(db: Session, user: User, booking_id: UUID, data) -> Booking:
    booking = get_booking(db, user, booking_id)
    if booking.status not in EDITABLE:
        raise BookingError("booking cannot be changed in its current status", 409)

    check_in = data.check_in or booking.check_in
    check_out = data.check_out or booking.check_out
    room_id = data.room_id or booking.room_id

    if check_out <= check_in:
        raise BookingError("check_out must be after check_in", 422)
    if (check_out - check_in).days > 90:
        raise BookingError("stay cannot exceed 90 nights", 422)

    period_changed = (check_in, check_out) != (booking.check_in, booking.check_out)
    if room_id != booking.room_id or period_changed:
        _check_room(db, room_id)
        if _overlaps(db, room_id, check_in, check_out, exclude_id=booking.id):
            raise BookingError("room is already booked for the selected dates", 409)

    booking.room_id = room_id
    booking.check_in = check_in
    booking.check_out = check_out
    if data.adults is not None:
        booking.adults = data.adults
    if data.children is not None:
        booking.children = data.children
    if data.notes is not None:
        booking.notes_enc = _encrypt_notes(booking.id, data.notes)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise BookingError("room is already booked for the selected dates", 409) from exc
    db.refresh(booking)
    return booking


def cancel_booking(db: Session, user: User, booking_id: UUID) -> Booking:
    booking = get_booking(db, user, booking_id)
    if booking.status not in EDITABLE:
        raise BookingError("booking cannot be cancelled in its current status", 409)
    booking.status = BookingStatus.CANCELLED

    from app.models.finance import Invoice, InvoiceStatus

    invoice = db.scalar(select(Invoice).where(Invoice.booking_id == booking.id))
    if invoice is not None and invoice.status == InvoiceStatus.ISSUED:
        invoice.status = InvoiceStatus.CANCELLED

    db.commit()
    db.refresh(booking)
    return booking
