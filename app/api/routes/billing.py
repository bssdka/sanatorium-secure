"""Счета и оплата (демо)."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.api.deps import client_ip, current_user
from app.core.security.audit import log_event
from app.db.session import get_db
from app.models.user import User
from app.schemas.billing import InvoiceOut
from app.services import billing as svc

router = APIRouter(prefix="/invoices", tags=["billing"])


def _reader(user: User = Depends(current_user)) -> User:
    if user.role.code == "client":
        return user
    if user.role.code == "employee" and user.employee_scope == "reception":
        return user
    raise HTTPException(403, "forbidden")


def _out(invoice) -> InvoiceOut:
    return InvoiceOut(
        id=invoice.id,
        number=invoice.number,
        booking_id=invoice.booking_id,
        amount=invoice.amount,
        currency=invoice.currency,
        status=invoice.status.value,
        issued_at=invoice.issued_at,
        due_at=invoice.due_at,
        paid_at=invoice.paid_at,
    )


@router.get("", response_model=list[InvoiceOut])
def list_invoices(
    db: Session = Depends(get_db),
    user: User = Depends(_reader),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[InvoiceOut]:
    return [_out(item) for item in svc.list_invoices(db, user, limit)]


@router.post("/{invoice_id}/pay", response_model=InvoiceOut)
def pay_invoice(
    invoice_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_reader),
) -> InvoiceOut:
    try:
        invoice = svc.pay_invoice(db, user, invoice_id)
    except svc.BillingError as exc:
        raise HTTPException(exc.status_code, exc.message) from exc

    log_event(
        db,
        action="invoice.paid",
        actor_user_id=user.id,
        actor_role=user.role.code,
        entity_schema="fin",
        entity_table="invoices",
        entity_id=str(invoice.id),
        ip=client_ip(request),
    )
    db.commit()
    return _out(invoice)
