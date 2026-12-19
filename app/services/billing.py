"""Счета и платежи — демонстрационный уровень (платёжный шлюз имитируется)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.booking import Booking, BookingStatus
from app.models.finance import (
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    Payment,
    PaymentMethod,
    PaymentStatus,
)
from app.models.user import User
from app.services.booking import estimate_price


class BillingError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def create_invoice_for_booking(db: Session, booking: Booking) -> Invoice:
    """Выставляет счёт на проживание по брони (если его ещё нет)."""
    existing = db.scalar(select(Invoice).where(Invoice.booking_id == booking.id))
    if existing is not None:
        return existing

    amount = estimate_price(db, booking.room_id, booking.check_in, booking.check_out) or Decimal("0.00")
    now = datetime.now(timezone.utc)
    nights = (booking.check_out - booking.check_in).days

    invoice = Invoice(
        id=uuid4(),
        number=f"INV-{now:%Y%m}-{uuid4().hex[:6].upper()}",
        booking_id=booking.id,
        client_id=booking.client_id,
        amount=amount,
        status=InvoiceStatus.ISSUED,
        due_at=now + timedelta(days=3),
    )
    invoice.items.append(
        InvoiceItem(
            item_kind="accommodation",
            description=f"Проживание, номер {booking.room.number}, {nights} ноч.",
            quantity=Decimal("1"),
            unit_price=amount,
        )
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


def list_invoices(db: Session, user: User, limit: int = 50) -> list[Invoice]:
    stmt = select(Invoice).order_by(Invoice.issued_at.desc()).limit(limit)
    if user.role.code == "client":
        stmt = stmt.where(Invoice.client_id == user.id)
    return list(db.scalars(stmt).unique())


def get_invoice(db: Session, user: User, invoice_id) -> Invoice:
    stmt = select(Invoice).where(Invoice.id == invoice_id)
    if user.role.code == "client":
        stmt = stmt.where(Invoice.client_id == user.id)
    invoice = db.scalar(stmt)
    if invoice is None:
        raise BillingError("invoice not found", 404)
    return invoice


def pay_invoice(db: Session, user: User, invoice_id) -> Invoice:
    """Имитация успешной оплаты: платёж фиксируется, бронь подтверждается."""
    invoice = get_invoice(db, user, invoice_id)
    if invoice.status == InvoiceStatus.PAID:
        raise BillingError("invoice is already paid", 409)
    if invoice.status != InvoiceStatus.ISSUED:
        raise BillingError("invoice cannot be paid in its current status", 409)

    booking = db.get(Booking, invoice.booking_id)
    if booking is not None and booking.status == BookingStatus.CANCELLED:
        raise BillingError("booking is cancelled", 409)

    now = datetime.now(timezone.utc)
    db.add(
        Payment(
            invoice_id=invoice.id,
            amount=invoice.amount,
            method=PaymentMethod.CARD,
            status=PaymentStatus.SUCCEEDED,
            provider="demo-gateway",
            provider_payment_id="demo-" + uuid4().hex[:12],
            pan_last4="4242",
            idempotency_key=uuid4(),
            paid_at=now,
        )
    )
    invoice.status = InvoiceStatus.PAID
    invoice.paid_at = now

    if booking is not None and booking.status == BookingStatus.AWAITING_PAYMENT:
        booking.status = BookingStatus.CONFIRMED

    db.commit()
    db.refresh(invoice)
    return invoice
