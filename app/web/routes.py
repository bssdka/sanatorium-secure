"""Серверные страницы (Jinja2) для демонстрации работы системы."""

from pathlib import Path
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, client_ip
from app.core.config import get_settings
from app.core.security.audit import log_event
from app.core.security.keys import blind_index, password_pepper, pii_cipher
from app.core.security.passwords import hash_password, verify_password
from app.core.security.sessions import check_csrf, find_session, revoke, start_session, touch
from app.db.session import get_db
from app.models.booking import Booking
from app.models.finance import Invoice
from app.models.user import Role, User, UserStatus
from app.schemas.booking import BookingCreate
from app.schemas.medical import DietAssignmentCreate, MealOrderCreate, PrescriptionCreate
from app.services import booking as booking_svc
from app.services import billing as billing_svc
from app.services import catering as catering_svc
from app.services import medical as medical_svc

BASE_DIR = Path(__file__).resolve().parent.parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
settings = get_settings()

router = APIRouter(include_in_schema=False)

ROLE_LABELS = {"client": "Клиент", "admin": "Администратор", "guest": "Гость"}
SCOPE_LABELS = {"reception": "ресепшн", "medical": "медперсонал", "catering": "питание"}

BOOKING_STATUS = {
    "draft": "Черновик",
    "awaiting_payment": "Ожидает оплаты",
    "confirmed": "Подтверждена",
    "checked_in": "Заселён",
    "checked_out": "Выбыл",
    "cancelled": "Отменена",
    "no_show": "Не явился",
}
PRESCRIPTION_STATUS = {
    "prescribed": "Назначено",
    "scheduled": "Запланировано",
    "in_progress": "Выполняется",
    "completed": "Завершено",
    "cancelled": "Отменено",
    "missed": "Пропущено",
}
SESSION_STATUS = {
    "planned": "Запланирован",
    "done": "Выполнен",
    "missed": "Пропущен",
    "cancelled": "Отменён",
}
MEAL_LABELS = {
    "breakfast": "Завтрак",
    "lunch": "Обед",
    "afternoon_snack": "Полдник",
    "dinner": "Ужин",
}
ORDER_STATUS = {"planned": "Запланирован", "served": "Выдан", "cancelled": "Отменён"}
INVOICE_STATUS = {
    "issued": "Выставлен",
    "partially_paid": "Частично оплачен",
    "paid": "Оплачен",
    "overdue": "Просрочен",
    "cancelled": "Отменён",
    "refunded": "Возврат",
}

FLASH = {
    "booking_created": "Бронь создана.",
    "booking_cancelled": "Бронь отменена.",
    "invoice_paid": "Счёт оплачен, бронь подтверждена.",
    "prescription_created": "Назначение создано.",
    "session_done": "Сеанс отмечен выполненным.",
    "diet_assigned": "Диета назначена.",
    "order_created": "Заказ питания создан.",
    "order_served": "Заказ выдан.",
    "registered": "Учётная запись создана. Войдите.",
    "logged_out": "Вы вышли из системы.",
}


# ---------------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------------

def _ctx(request: Request, db: Session) -> AuthContext | None:
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        return None
    row = find_session(db, token)
    if row is None:
        return None
    user = db.get(User, row.user_id)
    if user is None or user.status != UserStatus.ACTIVE:
        return None
    touch(db, row)
    return AuthContext(user=user, session=row)


def _name(user: User) -> str:
    try:
        return pii_cipher().decrypt(
            user.full_name_enc, table="core.users", column="full_name", record_id=user.id
        )
    except Exception:  # noqa: BLE001
        return "—"


def _role(user: User) -> str:
    if user.role.code == "employee":
        return "Сотрудник (" + SCOPE_LABELS.get(user.employee_scope or "", "") + ")"
    return ROLE_LABELS.get(user.role.code, user.role.code)


def _page(request: Request, ctx: AuthContext | None, **extra) -> dict:
    data = {
        "user": ctx.user if ctx else None,
        "user_name": _name(ctx.user) if ctx else "",
        "role_label": _role(ctx.user) if ctx else "",
        "csrf_token": request.cookies.get("csrf_token", ""),
        "message": FLASH.get(request.query_params.get("msg", "")),
        "error": request.query_params.get("err"),
    }
    data.update(extra)
    return data


def _anon(request: Request, **extra) -> dict:
    data = {
        "user": None,
        "user_name": "",
        "role_label": "",
        "csrf_token": "",
        "message": FLASH.get(request.query_params.get("msg", "")),
        "error": request.query_params.get("err"),
    }
    data.update(extra)
    return data


def _render(request: Request, name: str, ctx: dict, status_code: int = 200):
    ctx.setdefault("request", request)
    return templates.TemplateResponse(name, ctx, status_code=status_code)


def _deny(request: Request, ctx: AuthContext, message: str):
    return _render(
        request, "error.html", _page(request, ctx, error=message), status_code=403
    )


def _redirect_error(path: str, message: str):
    return RedirectResponse(path + "?err=" + quote(message), status_code=303)


def _is_doctor(user: User) -> bool:
    return user.role.code == "employee" and user.employee_scope == "medical"


def _is_catering(user: User) -> bool:
    return user.role.code == "employee" and user.employee_scope == "catering"


def _employee(user: User) -> bool:
    return user.role.code == "employee"


def _booking_options(db: Session) -> list[dict]:
    rows = []
    for b in db.scalars(select(Booking).order_by(Booking.created_at.desc()).limit(50)):
        rows.append(
            {
                "id": str(b.id),
                "label": f"{str(b.id)[:8]} · комн. {b.room.number} · {b.check_in} — {b.check_out}",
            }
        )
    return rows


# ---------------------------------------------------------------------
# Вход, регистрация, выход
# ---------------------------------------------------------------------

@router.get("/")
def index(request: Request, db: Session = Depends(get_db)):
    ctx = _ctx(request, db)
    return RedirectResponse("/dashboard" if ctx else "/login", status_code=303)


@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request, db: Session = Depends(get_db)):
    if _ctx(request, db) is not None:
        return RedirectResponse("/dashboard", status_code=303)
    return _render(request, "login.html", _anon(request, email=""))


@router.post("/login")
def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = db.scalar(select(User).where(User.email_hmac == blind_index()(email)))
    if user is None or not verify_password(password, user.password_hash, password_pepper()):
        log_event(
            db,
            action="auth.login",
            outcome="denied",
            actor_user_id=user.id if user else None,
            actor_role=user.role.code if user else None,
            ip=client_ip(request),
            details={"reason": "invalid_credentials"},
        )
        db.commit()
        return _render(
            request,
            "login.html",
            _anon(request, email=email, error="Неверный e-mail или пароль"),
            status_code=401,
        )

    log_event(
        db,
        action="auth.login",
        actor_user_id=user.id,
        actor_role=user.role.code,
        ip=client_ip(request),
    )
    token, csrf, _ = start_session(
        db, user.id, client_ip(request) or "0.0.0.0", request.headers.get("user-agent")
    )
    response = RedirectResponse("/dashboard", status_code=303)
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.session_ttl_minutes * 60,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        "csrf_token",
        csrf,
        max_age=settings.session_ttl_minutes * 60,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return response


@router.get("/register", response_class=HTMLResponse)
def register_form(request: Request):
    return _render(request, "register.html", _anon(request, form={}))


@router.post("/register")
def register_submit(
    request: Request,
    full_name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    phone: str = Form(""),
    db: Session = Depends(get_db),
):
    form = {"full_name": full_name, "email": email, "phone": phone}
    if len(password) < 10:
        return _render(
            request,
            "register.html",
            _anon(request, form=form, error="Пароль должен быть не короче 10 символов"),
            status_code=422,
        )

    email_hmac = blind_index()(email)
    if db.scalar(select(User.id).where(User.email_hmac == email_hmac)) is not None:
        return _render(
            request,
            "register.html",
            _anon(request, form=form, error="Пользователь с таким e-mail уже зарегистрирован"),
            status_code=409,
        )

    role = db.scalar(select(Role).where(Role.code == "client"))
    user_id = uuid4()
    cipher = pii_cipher()
    phone = phone.strip() or None
    user = User(
        id=user_id,
        role_id=role.id,
        email_hmac=email_hmac,
        email_enc=cipher.encrypt(email, table="core.users", column="email", record_id=user_id),
        full_name_enc=cipher.encrypt(
            full_name, table="core.users", column="full_name", record_id=user_id
        ),
        phone_enc=cipher.encrypt(phone, table="core.users", column="phone", record_id=user_id)
        if phone
        else None,
        phone_hmac=blind_index()(phone) if phone else None,
        password_hash=hash_password(password, password_pepper()),
        status=UserStatus.ACTIVE,
    )
    db.add(user)
    db.commit()
    log_event(
        db,
        action="auth.register",
        actor_user_id=user.id,
        actor_role="client",
        entity_schema="core",
        entity_table="users",
        entity_id=str(user.id),
        ip=client_ip(request),
    )
    db.commit()
    return RedirectResponse("/login?msg=registered", status_code=303)


@router.post("/logout")
def logout(request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db)):
    ctx = _ctx(request, db)
    if ctx is None:
        return RedirectResponse("/login", status_code=303)
    if not check_csrf(ctx.session, csrf_token):
        return _deny(request, ctx, "Неверный CSRF-токен")
    log_event(db, action="auth.logout", actor_user_id=ctx.user.id, actor_role=ctx.user.role.code)
    revoke(db, ctx.session, "user logout")
    response = RedirectResponse("/login?msg=logged_out", status_code=303)
    response.delete_cookie(settings.session_cookie_name, path="/")
    response.delete_cookie("csrf_token", path="/")
    return response


# ---------------------------------------------------------------------
# Личный кабинет
# ---------------------------------------------------------------------

@router.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)):
    ctx = _ctx(request, db)
    if ctx is None:
        return RedirectResponse("/login", status_code=303)
    user = ctx.user
    stats = []

    if user.role.code == "client":
        stats = [
            {"title": "Мои брони", "value": len(booking_svc.list_bookings(db, user, limit=100)), "href": "/bookings"},
            {"title": "Назначения", "value": len(medical_svc.list_prescriptions(db, user, 100)), "href": "/prescriptions"},
            {"title": "Заказы питания", "value": len(catering_svc.list_meal_orders(db, user, 100)), "href": "/nutrition"},
        ]
    elif _is_doctor(user):
        stats = [
            {"title": "Назначений", "value": len(medical_svc.list_prescriptions(db, user, 100)), "href": "/prescriptions"},
            {"title": "Броней", "value": len(booking_svc.list_bookings(db, user, limit=100)), "href": "/bookings"},
        ]
    elif user.role.code == "employee" and user.employee_scope == "reception":
        stats = [
            {"title": "Броней всего", "value": len(booking_svc.list_bookings(db, user, limit=100)), "href": "/bookings"},
        ]
    elif _is_catering(user):
        stats = [
            {"title": "Заказов питания", "value": len(catering_svc.list_meal_orders(db, user, 100)), "href": "/nutrition"},
        ]
    elif user.role.code == "admin":
        count = db.scalar(text("SELECT count(*) FROM audit.events"))
        stats = [{"title": "Событий в журнале", "value": int(count or 0), "href": "/audit"}]

    return _render(request, "dashboard.html", _page(request, ctx, stats=stats))


# ---------------------------------------------------------------------
# Брони
# ---------------------------------------------------------------------

@router.get("/bookings", response_class=HTMLResponse)
def bookings_page(request: Request, db: Session = Depends(get_db)):
    ctx = _ctx(request, db)
    if ctx is None:
        return RedirectResponse("/login", status_code=303)
    user = ctx.user
    if user.role.code == "admin":
        return _deny(request, ctx, "Раздел недоступен администратору")

    items = booking_svc.list_bookings(db, user, limit=100)
    invoices = {}
    if items:
        stmt = select(Invoice).where(Invoice.booking_id.in_([b.id for b in items]))
        invoices = {str(inv.booking_id): inv for inv in db.scalars(stmt)}

    rows = []
    for b in items:
        price = booking_svc.estimate_price(db, b.room_id, b.check_in, b.check_out)
        inv = invoices.get(str(b.id))
        rows.append(
            {
                "id": str(b.id),
                "room": b.room.number,
                "category": b.room.category.name,
                "check_in": b.check_in,
                "check_out": b.check_out,
                "nights": (b.check_out - b.check_in).days,
                "status": BOOKING_STATUS.get(b.status.value, b.status.value),
                "price": f"{price:,.0f} ₽".replace(",", " ") if price is not None else "—",
                "client": str(b.client_id)[:8],
                "notes": booking_svc.decrypt_notes(b) or "",
                "can_cancel": b.status.value in ("draft", "awaiting_payment", "confirmed"),
                "invoice_number": inv.number if inv else "—",
                "invoice_status": INVOICE_STATUS.get(inv.status.value, inv.status.value) if inv else "—",
                "invoice_id": str(inv.id) if inv else "",
                "can_pay": inv is not None and inv.status.value == "issued",
            }
        )

    rooms = db.execute(
        text("SELECT room_id, category_name FROM core.v_rate_card ORDER BY room_id")
    ).mappings().all()

    return _render(
        request,
        "bookings.html",
        _page(request, ctx, rows=rows, rooms=rooms, can_create=(user.role.code == "client")),
    )


@router.post("/bookings")
def bookings_create(
    request: Request,
    room_id: int = Form(...),
    check_in: str = Form(...),
    check_out: str = Form(...),
    adults: int = Form(1),
    children: int = Form(0),
    notes: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    ctx = _ctx(request, db)
    if ctx is None:
        return RedirectResponse("/login", status_code=303)
    if ctx.user.role.code != "client":
        return _deny(request, ctx, "Создание брони доступно клиенту")
    if not check_csrf(ctx.session, csrf_token):
        return _deny(request, ctx, "Неверный CSRF-токен")

    try:
        payload = BookingCreate(
            room_id=room_id,
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            children=children,
            notes=notes.strip() or None,
        )
        booking = booking_svc.create_booking(db, ctx.user, payload)
    except ValidationError:
        return _redirect_error(
            "/bookings", "Проверьте даты: выезд позже заезда, срок проживания до 90 ночей"
        )
    except booking_svc.BookingError as exc:
        return _redirect_error("/bookings", exc.message)

    log_event(
        db,
        action="booking.create",
        actor_user_id=ctx.user.id,
        actor_role=ctx.user.role.code,
        entity_schema="core",
        entity_table="bookings",
        entity_id=str(booking.id),
        ip=client_ip(request),
    )
    db.commit()
    return RedirectResponse("/bookings?msg=booking_created", status_code=303)


@router.post("/bookings/{booking_id}/cancel")
def bookings_cancel(
    booking_id: UUID,
    request: Request,
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    ctx = _ctx(request, db)
    if ctx is None:
        return RedirectResponse("/login", status_code=303)
    if not check_csrf(ctx.session, csrf_token):
        return _deny(request, ctx, "Неверный CSRF-токен")
    try:
        booking = booking_svc.cancel_booking(db, ctx.user, booking_id)
    except booking_svc.BookingError as exc:
        return _redirect_error("/bookings", exc.message)
    log_event(
        db,
        action="booking.cancel",
        actor_user_id=ctx.user.id,
        actor_role=ctx.user.role.code,
        entity_schema="core",
        entity_table="bookings",
        entity_id=str(booking.id),
        ip=client_ip(request),
    )
    db.commit()
    return RedirectResponse("/bookings?msg=booking_cancelled", status_code=303)


@router.post("/invoices/{invoice_id}/pay")
def invoice_pay(
    invoice_id: UUID,
    request: Request,
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    ctx = _ctx(request, db)
    if ctx is None:
        return RedirectResponse("/login", status_code=303)
    if not check_csrf(ctx.session, csrf_token):
        return _deny(request, ctx, "Неверный CSRF-токен")
    try:
        invoice = billing_svc.pay_invoice(db, ctx.user, invoice_id)
    except billing_svc.BillingError as exc:
        return _redirect_error("/bookings", exc.message)

    log_event(
        db,
        action="invoice.paid",
        actor_user_id=ctx.user.id,
        actor_role=ctx.user.role.code,
        entity_schema="fin",
        entity_table="invoices",
        entity_id=str(invoice.id),
        ip=client_ip(request),
    )
    db.commit()
    return RedirectResponse("/bookings?msg=invoice_paid", status_code=303)


# ---------------------------------------------------------------------
# Процедуры
# ---------------------------------------------------------------------

@router.get("/prescriptions", response_class=HTMLResponse)
def prescriptions_page(request: Request, db: Session = Depends(get_db)):
    ctx = _ctx(request, db)
    if ctx is None:
        return RedirectResponse("/login", status_code=303)
    user = ctx.user
    doctor = _is_doctor(user)
    if not (user.role.code == "client" or doctor):
        return _deny(request, ctx, "Раздел доступен клиенту и медперсоналу")

    rows = []
    for p in medical_svc.list_prescriptions(db, user, 100):
        rows.append(
            {
                "id": str(p.id),
                "procedure": p.procedure.name,
                "category": p.procedure.category,
                "client": str(p.client_id)[:8],
                "status": PRESCRIPTION_STATUS.get(p.status.value, p.status.value),
                "planned": p.sessions_planned,
                "done": sum(1 for s in p.sessions if s.status.value == "done"),
                "valid_from": p.valid_from,
                "valid_to": p.valid_to,
                "diagnosis": medical_svc.decrypt(
                    p.diagnosis_enc, "med.prescriptions", "diagnosis", p.id
                ),
                "sessions": [
                    {
                        "id": str(s.id),
                        "when": s.scheduled_at.strftime("%d.%m.%Y %H:%M"),
                        "cabinet": s.cabinet or "—",
                        "status": SESSION_STATUS.get(s.status.value, s.status.value),
                        "can_complete": doctor and s.status.value == "planned",
                    }
                    for s in p.sessions
                ],
            }
        )

    procedures = medical_svc.list_procedures(db) if doctor else []
    bookings_rows = _booking_options(db) if doctor else []

    return _render(
        request,
        "prescriptions.html",
        _page(
            request,
            ctx,
            rows=rows,
            can_create=doctor,
            procedures=procedures,
            bookings=bookings_rows,
        ),
    )


@router.post("/prescriptions")
def prescriptions_create(
    request: Request,
    booking_id: str = Form(...),
    procedure_id: int = Form(...),
    sessions_planned: int = Form(5),
    cabinet: str = Form(""),
    diagnosis: str = Form(""),
    notes: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    ctx = _ctx(request, db)
    if ctx is None:
        return RedirectResponse("/login", status_code=303)
    if not _is_doctor(ctx.user):
        return _deny(request, ctx, "Назначать процедуры может только медперсонал")
    if not check_csrf(ctx.session, csrf_token):
        return _deny(request, ctx, "Неверный CSRF-токен")

    try:
        payload = PrescriptionCreate(
            booking_id=booking_id,
            procedure_id=procedure_id,
            sessions_planned=sessions_planned,
            cabinet=cabinet.strip() or None,
            diagnosis=diagnosis.strip() or None,
            notes=notes.strip() or None,
        )
        prescription = medical_svc.create_prescription(db, ctx.user, payload)
    except ValidationError:
        return _redirect_error("/prescriptions", "Проверьте параметры назначения")
    except medical_svc.MedicalError as exc:
        return _redirect_error("/prescriptions", exc.message)

    log_event(
        db,
        action="prescription.create",
        actor_user_id=ctx.user.id,
        actor_role="employee",
        entity_schema="med",
        entity_table="prescriptions",
        entity_id=str(prescription.id),
        ip=client_ip(request),
    )
    db.commit()
    return RedirectResponse("/prescriptions?msg=prescription_created", status_code=303)


@router.post("/procedure-sessions/{session_id}/complete")
def session_complete(
    session_id: UUID,
    request: Request,
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    ctx = _ctx(request, db)
    if ctx is None:
        return RedirectResponse("/login", status_code=303)
    if not _is_doctor(ctx.user):
        return _deny(request, ctx, "Отмечать выполнение может только медперсонал")
    if not check_csrf(ctx.session, csrf_token):
        return _deny(request, ctx, "Неверный CSRF-токен")
    try:
        session = medical_svc.complete_session(db, ctx.user, session_id)
    except medical_svc.MedicalError as exc:
        return _redirect_error("/prescriptions", exc.message)
    log_event(
        db,
        action="procedure_session.complete",
        actor_user_id=ctx.user.id,
        actor_role="employee",
        entity_schema="med",
        entity_table="procedure_sessions",
        entity_id=str(session.id),
        ip=client_ip(request),
    )
    db.commit()
    return RedirectResponse("/prescriptions?msg=session_done", status_code=303)


# ---------------------------------------------------------------------
# Питание
# ---------------------------------------------------------------------

@router.get("/nutrition", response_class=HTMLResponse)
def nutrition_page(request: Request, db: Session = Depends(get_db)):
    ctx = _ctx(request, db)
    if ctx is None:
        return RedirectResponse("/login", status_code=303)
    user = ctx.user
    doctor = _is_doctor(user)
    catering = _is_catering(user)

    diets = [{"id": d.id, "code": d.code, "name": d.name} for d in medical_svc.list_diets(db)]
    menu = [
        {
            "id": m.id,
            "name": m.name,
            "meal_type": MEAL_LABELS.get(m.meal_type.value, m.meal_type.value),
            "calories": m.calories,
            "tags": ", ".join(m.diet_tags or []),
        }
        for m in catering_svc.list_menu(db)
    ]

    assignments = []
    if user.role.code == "client" or doctor:
        assignments = [
            {
                "diet_code": a.diet.code,
                "diet_name": a.diet.name,
                "valid_from": a.valid_from,
                "valid_to": a.valid_to,
                "notes": medical_svc.decrypt(
                    a.notes_enc, "med.diet_assignments", "notes", a.id
                ),
                "booking": str(a.booking_id)[:8],
            }
            for a in medical_svc.list_diet_assignments(db, user, 100)
        ]

    orders = []
    if user.role.code == "client" or catering:
        orders = [
            {
                "id": o.id,
                "served_on": o.served_on,
                "meal_type": MEAL_LABELS.get(o.meal_type.value, o.meal_type.value),
                "menu": o.menu_item.name if o.menu_item else "—",
                "portions": o.portions,
                "status": ORDER_STATUS.get(o.status.value, o.status.value),
                "status_code": o.status.value,
            }
            for o in catering_svc.list_meal_orders(db, user, 100)
        ]

    return _render(
        request,
        "nutrition.html",
        _page(
            request,
            ctx,
            diets=diets,
            menu=menu,
            assignments=assignments,
            orders=orders,
            is_doctor=doctor,
            is_catering=catering,
            bookings=_booking_options(db) if (doctor or catering) else [],
        ),
    )


@router.post("/nutrition/diet")
def nutrition_diet(
    request: Request,
    booking_id: str = Form(...),
    diet_id: int = Form(...),
    valid_from: str = Form(""),
    valid_to: str = Form(""),
    notes: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    ctx = _ctx(request, db)
    if ctx is None:
        return RedirectResponse("/login", status_code=303)
    if not _is_doctor(ctx.user):
        return _deny(request, ctx, "Назначать диету может только медперсонал")
    if not check_csrf(ctx.session, csrf_token):
        return _deny(request, ctx, "Неверный CSRF-токен")

    try:
        payload = DietAssignmentCreate(
            booking_id=booking_id,
            diet_id=diet_id,
            valid_from=valid_from or None,
            valid_to=valid_to or None,
            notes=notes.strip() or None,
        )
        assignment = medical_svc.assign_diet(db, ctx.user, payload)
    except ValidationError:
        return _redirect_error("/nutrition", "Проверьте параметры назначения диеты")
    except medical_svc.MedicalError as exc:
        return _redirect_error("/nutrition", exc.message)

    log_event(
        db,
        action="diet.assign",
        actor_user_id=ctx.user.id,
        actor_role="employee",
        entity_schema="med",
        entity_table="diet_assignments",
        entity_id=str(assignment.id),
        ip=client_ip(request),
    )
    db.commit()
    return RedirectResponse("/nutrition?msg=diet_assigned", status_code=303)


@router.post("/nutrition/order")
def nutrition_order(
    request: Request,
    booking_id: str = Form(...),
    served_on: str = Form(...),
    meal_type: str = Form(...),
    menu_item_id: int = Form(...),
    portions: int = Form(1),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    ctx = _ctx(request, db)
    if ctx is None:
        return RedirectResponse("/login", status_code=303)
    if not _is_catering(ctx.user):
        return _deny(request, ctx, "Создавать заказы питания может только сотрудник столовой")
    if not check_csrf(ctx.session, csrf_token):
        return _deny(request, ctx, "Неверный CSRF-токен")

    try:
        payload = MealOrderCreate(
            booking_id=booking_id,
            served_on=served_on,
            meal_type=meal_type,
            menu_item_id=menu_item_id,
            portions=portions,
        )
        order = catering_svc.create_meal_order(db, ctx.user, payload)
    except ValidationError:
        return _redirect_error("/nutrition", "Проверьте параметры заказа")
    except catering_svc.NutritionError as exc:
        return _redirect_error("/nutrition", exc.message)

    log_event(
        db,
        action="meal_order.create",
        actor_user_id=ctx.user.id,
        actor_role="employee",
        entity_schema="catering",
        entity_table="meal_orders",
        entity_id=str(order.id),
        ip=client_ip(request),
    )
    db.commit()
    return RedirectResponse("/nutrition?msg=order_created", status_code=303)


@router.post("/nutrition/orders/{order_id}/serve")
def nutrition_serve(
    order_id: int,
    request: Request,
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    ctx = _ctx(request, db)
    if ctx is None:
        return RedirectResponse("/login", status_code=303)
    if not _is_catering(ctx.user):
        return _deny(request, ctx, "Отмечать выдачу может только сотрудник столовой")
    if not check_csrf(ctx.session, csrf_token):
        return _deny(request, ctx, "Неверный CSRF-токен")
    try:
        order = catering_svc.mark_served(db, order_id, ctx.user)
    except catering_svc.NutritionError as exc:
        return _redirect_error("/nutrition", exc.message)
    log_event(
        db,
        action="meal_order.serve",
        actor_user_id=ctx.user.id,
        actor_role="employee",
        entity_schema="catering",
        entity_table="meal_orders",
        entity_id=str(order.id),
        ip=client_ip(request),
    )
    db.commit()
    return RedirectResponse("/nutrition?msg=order_served", status_code=303)


# ---------------------------------------------------------------------
# Журнал аудита
# ---------------------------------------------------------------------

@router.get("/audit", response_class=HTMLResponse)
def audit_page(request: Request, db: Session = Depends(get_db)):
    ctx = _ctx(request, db)
    if ctx is None:
        return RedirectResponse("/login", status_code=303)
    if ctx.user.role.code != "admin":
        return _deny(request, ctx, "Журнал доступен только администратору")

    rows = db.execute(
        text(
            """
            SELECT occurred_at, actor_role, action, entity_table, entity_id, outcome
            FROM audit.events
            ORDER BY occurred_at DESC, id DESC
            LIMIT 100
            """
        )
    ).mappings().all()

    view = [
        {
            "time": r["occurred_at"].strftime("%d.%m.%Y %H:%M:%S"),
            "role": r["actor_role"],
            "action": r["action"],
            "entity": (r["entity_table"] or "")
            + ((" / " + (r["entity_id"] or "")[:8]) if r["entity_id"] else ""),
            "outcome": r["outcome"],
        }
        for r in rows
    ]
    return _render(request, "audit.html", _page(request, ctx, rows=view))
