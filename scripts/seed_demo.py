"""Демонстрационные данные для стенда.

Запуск:  .venv\\Scripts\\python scripts\\seed_demo.py
Требует: применённую схему БД и справочники (sql/01...03), запущенный PostgreSQL.
"""

import sys
from datetime import date
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from sqlalchemy import select  # noqa: E402

from app.core.security.keys import blind_index, password_pepper, pii_cipher  # noqa: E402
from app.core.security.passwords import hash_password  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models.booking import Booking  # noqa: E402
from app.models.finance import Invoice  # noqa: E402
from app.models.user import Role, User, UserStatus  # noqa: E402
from app.schemas.booking import BookingCreate  # noqa: E402
from app.schemas.medical import (  # noqa: E402
    DietAssignmentCreate,
    MealOrderCreate,
    PrescriptionCreate,
)
from app.services import booking as booking_svc  # noqa: E402
from app.services import billing as billing_svc  # noqa: E402
from app.services import catering as catering_svc  # noqa: E402
from app.services import medical as medical_svc  # noqa: E402

PASSWORD = "Demo12345!"

USERS = [
    ("client@example.com", "Иванов Иван Иванович", "client", None),
    ("reception@example.com", "Петрова Анна Сергеевна", "employee", "reception"),
    ("doctor@example.com", "Сидоров Олег Петрович", "employee", "medical"),
    ("catering@example.com", "Кузнецова Мария Ивановна", "employee", "catering"),
    ("admin@example.com", "Администратор системы", "admin", None),
]


def get_or_create_user(db, email: str, full_name: str, role_code: str, scope: str | None) -> User:
    email_hmac = blind_index()(email)
    user = db.scalar(select(User).where(User.email_hmac == email_hmac))
    if user is not None:
        return user

    role = db.scalar(select(Role).where(Role.code == role_code))
    user_id = uuid4()
    cipher = pii_cipher()
    user = User(
        id=user_id,
        role_id=role.id,
        employee_scope=scope,
        email_hmac=email_hmac,
        email_enc=cipher.encrypt(email, table="core.users", column="email", record_id=user_id),
        full_name_enc=cipher.encrypt(
            full_name, table="core.users", column="full_name", record_id=user_id
        ),
        password_hash=hash_password(PASSWORD, password_pepper()),
        status=UserStatus.ACTIVE,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def main() -> None:
    db = SessionLocal()
    try:
        users = {email: get_or_create_user(db, email, name, role, scope) for email, name, role, scope in USERS}
        client = users["client@example.com"]
        doctor = users["doctor@example.com"]
        catering = users["catering@example.com"]

        existing = db.scalar(select(Booking).where(Booking.client_id == client.id).limit(1))
        if existing is not None:
            print("Демо-данные уже созданы — пропускаю.")
            return

        first = booking_svc.create_booking(
            db,
            client,
            BookingCreate(room_id=1, check_in=date(2026, 12, 20), check_out=date(2026, 12, 27), adults=2,
                          notes="Поздний заезд после 21:00"),
        )
        second = booking_svc.create_booking(
            db,
            client,
            BookingCreate(room_id=12, check_in=date(2027, 1, 10), check_out=date(2027, 1, 17), adults=1),
        )
        print(f"Брони: {first.id} (комн. 1), {second.id} (комн. 12)")

        invoice = db.scalar(select(Invoice).where(Invoice.booking_id == first.id))
        billing_svc.pay_invoice(db, client, invoice.id)
        print(f"Счёт {invoice.number} оплачен — бронь подтверждена")

        veins = medical_svc.create_prescription(
            db,
            doctor,
            PrescriptionCreate(
                booking_id=first.id, procedure_id=1, sessions_planned=5,
                valid_from=date(2026, 12, 21), valid_to=date(2026, 12, 26),
                diagnosis="Хронический гастрит, ремиссия", notes="Щадящий режим",
                cabinet="Кабинет 204",
            ),
        )
        physio = medical_svc.create_prescription(
            db,
            doctor,
            PrescriptionCreate(
                booking_id=first.id, procedure_id=9, sessions_planned=3,
                valid_from=date(2026, 12, 22), valid_to=date(2026, 12, 25),
                cabinet="Зал ЛФК",
            ),
        )
        medical_svc.complete_session(db, doctor, veins.sessions[0].id, "Перенесено удовлетворительно")
        print(f"Назначения: {veins.id}, {physio.id}")

        medical_svc.assign_diet(
            db,
            doctor,
            DietAssignmentCreate(
                booking_id=first.id, diet_id=5,
                valid_from=date(2026, 12, 20), valid_to=date(2026, 12, 27),
                notes="Стол № 5",
            ),
        )

        orders = [
            catering_svc.create_meal_order(db, catering, MealOrderCreate(
                booking_id=first.id, served_on=date(2026, 12, 21), meal_type="breakfast", menu_item_id=1)),
            catering_svc.create_meal_order(db, catering, MealOrderCreate(
                booking_id=first.id, served_on=date(2026, 12, 21), meal_type="lunch", menu_item_id=9)),
            catering_svc.create_meal_order(db, catering, MealOrderCreate(
                booking_id=first.id, served_on=date(2026, 12, 21), meal_type="dinner", menu_item_id=19)),
        ]
        catering_svc.mark_served(db, orders[0].id, catering)
        print(f"Заказы питания: {len(orders)}")

        print()
        print("Учётные записи (пароль у всех):", PASSWORD)
        for email, _, role, scope in USERS:
            print(f"  {email:24s} {role}{('/' + scope) if scope else ''}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
