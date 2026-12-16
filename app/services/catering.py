"""Меню и заказы питания."""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.booking import Booking
from app.models.catering import MealOrder, MealType, MenuItem, OrderStatus
from app.models.user import User


class NutritionError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def list_menu(db: Session, meal_type: str | None = None, diet_code: str | None = None) -> list[MenuItem]:
    stmt = (
        select(MenuItem)
        .where(MenuItem.is_active.is_(True))
        .order_by(MenuItem.meal_type, MenuItem.name)
    )
    if meal_type:
        try:
            stmt = stmt.where(MenuItem.meal_type == MealType(meal_type))
        except ValueError as exc:
            raise NutritionError("unknown meal_type", 422) from exc
    if diet_code:
        stmt = stmt.where(MenuItem.diet_tags.any(diet_code))
    return list(db.scalars(stmt))


def list_meal_orders(db: Session, user: User, limit: int = 100) -> list[MealOrder]:
    stmt = (
        select(MealOrder)
        .order_by(MealOrder.served_on.desc(), MealOrder.meal_type)
        .limit(limit)
    )
    if user.role.code == "client":
        stmt = stmt.join(Booking, Booking.id == MealOrder.booking_id).where(
            Booking.client_id == user.id
        )
    return list(db.scalars(stmt).unique())


def create_meal_order(db: Session, staff: User, data) -> MealOrder:
    if db.get(Booking, data.booking_id) is None:
        raise NutritionError("booking not found", 404)

    item = db.get(MenuItem, data.menu_item_id)
    if item is None:
        raise NutritionError("menu item not found", 404)

    try:
        meal_type = MealType(data.meal_type)
    except ValueError as exc:
        raise NutritionError("unknown meal_type", 422) from exc

    order = MealOrder(
        booking_id=data.booking_id,
        served_on=data.served_on,
        meal_type=meal_type,
        menu_item_id=item.id,
        portions=data.portions,
        status=OrderStatus.PLANNED,
    )
    db.add(order)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise NutritionError("meal is already ordered for this booking and day", 409) from exc
    db.refresh(order)
    return order


def mark_served(db: Session, order_id: int, staff: User) -> MealOrder:
    order = db.get(MealOrder, order_id)
    if order is None:
        raise NutritionError("meal order not found", 404)
    if order.status != OrderStatus.PLANNED:
        raise NutritionError("meal order is already processed", 409)
    order.status = OrderStatus.SERVED
    order.served_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(order)
    return order
