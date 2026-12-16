"""Питание: диеты, меню, заказы."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import client_ip, current_user
from app.core.security.audit import log_event
from app.db.session import get_db
from app.models.catering import MealOrder
from app.models.user import User
from app.schemas.medical import (
    DietAssignmentCreate,
    DietAssignmentOut,
    DietOut,
    MealOrderCreate,
    MealOrderOut,
    MenuItemOut,
)
from app.services import catering as cafe_svc
from app.services import medical as med_svc

router = APIRouter(tags=["nutrition"])


def _medical_staff(user: User = Depends(current_user)) -> User:
    if user.role.code == "employee" and user.employee_scope == "medical":
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")


def _catering_staff(user: User = Depends(current_user)) -> User:
    if user.role.code == "employee" and user.employee_scope == "catering":
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")


def _meal_reader(user: User = Depends(current_user)) -> User:
    if user.role.code == "client":
        return user
    if user.role.code == "employee" and user.employee_scope == "catering":
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")


def _diet_reader(user: User = Depends(current_user)) -> User:
    if user.role.code == "client":
        return user
    if user.role.code == "employee" and user.employee_scope == "medical":
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")


@router.get("/diets", response_model=list[DietOut], tags=["catalog"])
def list_diets(db: Session = Depends(get_db)) -> list[DietOut]:
    return [
        DietOut(id=item.id, code=item.code, name=item.name, description=item.description)
        for item in med_svc.list_diets(db)
    ]


@router.get("/menu-items", response_model=list[MenuItemOut], tags=["catalog"])
def list_menu_items(
    meal_type: str | None = Query(default=None),
    diet_code: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[MenuItemOut]:
    try:
        items = cafe_svc.list_menu(db, meal_type, diet_code)
    except cafe_svc.NutritionError as exc:
        raise HTTPException(exc.status_code, exc.message) from exc
    return [
        MenuItemOut(
            id=item.id,
            name=item.name,
            meal_type=item.meal_type.value,
            calories=item.calories,
            protein_g=item.protein_g,
            fat_g=item.fat_g,
            carbs_g=item.carbs_g,
            diet_tags=list(item.diet_tags or []),
        )
        for item in items
    ]


def _assignment_out(item) -> DietAssignmentOut:
    return DietAssignmentOut(
        id=item.id,
        booking_id=item.booking_id,
        diet_id=item.diet_id,
        diet_code=item.diet.code,
        diet_name=item.diet.name,
        valid_from=item.valid_from,
        valid_to=item.valid_to,
        notes=med_svc.decrypt(item.notes_enc, "med.diet_assignments", "notes", item.id),
    )


@router.get("/diet-assignments", response_model=list[DietAssignmentOut])
def list_diet_assignments(
    db: Session = Depends(get_db),
    user: User = Depends(_diet_reader),
    limit: int = Query(default=100, ge=1, le=200),
) -> list[DietAssignmentOut]:
    return [_assignment_out(item) for item in med_svc.list_diet_assignments(db, user, limit)]


@router.post("/diet-assignments", response_model=DietAssignmentOut, status_code=201)
def assign_diet(
    payload: DietAssignmentCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_medical_staff),
) -> DietAssignmentOut:
    try:
        assignment = med_svc.assign_diet(db, user, payload)
    except med_svc.MedicalError as exc:
        raise HTTPException(exc.status_code, exc.message) from exc

    log_event(
        db,
        action="diet.assign",
        actor_user_id=user.id,
        actor_role="employee",
        entity_schema="med",
        entity_table="diet_assignments",
        entity_id=str(assignment.id),
        ip=client_ip(request),
        details={"diet_id": assignment.diet_id},
    )
    db.commit()
    return _assignment_out(assignment)


def _meal_out(order: MealOrder) -> MealOrderOut:
    return MealOrderOut(
        id=order.id,
        booking_id=order.booking_id,
        served_on=order.served_on,
        meal_type=order.meal_type.value,
        menu_item_id=order.menu_item_id,
        menu_item_name=order.menu_item.name if order.menu_item else None,
        portions=order.portions,
        status=order.status.value,
        served_at=order.served_at,
    )


@router.get("/meal-orders", response_model=list[MealOrderOut])
def list_meal_orders(
    db: Session = Depends(get_db),
    user: User = Depends(_meal_reader),
    limit: int = Query(default=100, ge=1, le=200),
) -> list[MealOrderOut]:
    return [_meal_out(item) for item in cafe_svc.list_meal_orders(db, user, limit)]


@router.post("/meal-orders", response_model=MealOrderOut, status_code=201)
def create_meal_order(
    payload: MealOrderCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_catering_staff),
) -> MealOrderOut:
    try:
        order = cafe_svc.create_meal_order(db, user, payload)
    except cafe_svc.NutritionError as exc:
        raise HTTPException(exc.status_code, exc.message) from exc

    log_event(
        db,
        action="meal_order.create",
        actor_user_id=user.id,
        actor_role="employee",
        entity_schema="catering",
        entity_table="meal_orders",
        entity_id=str(order.id),
        ip=client_ip(request),
    )
    db.commit()
    return _meal_out(order)


@router.post("/meal-orders/{order_id}/serve", response_model=MealOrderOut)
def serve_meal_order(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_catering_staff),
) -> MealOrderOut:
    try:
        order = cafe_svc.mark_served(db, order_id, user)
    except cafe_svc.NutritionError as exc:
        raise HTTPException(exc.status_code, exc.message) from exc

    log_event(
        db,
        action="meal_order.serve",
        actor_user_id=user.id,
        actor_role="employee",
        entity_schema="catering",
        entity_table="meal_orders",
        entity_id=str(order.id),
        ip=client_ip(request),
    )
    db.commit()
    return _meal_out(order)
