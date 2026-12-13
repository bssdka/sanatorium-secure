"""Точка входа приложения FastAPI.

Этап 2: каркас — проверка работоспособности и чтение справочника номеров.
Полноценные роутеры (бронирование, процедуры, питание) появятся на этапе 3.
"""

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    docs_url="/docs" if settings.debug else None,
    redoc_url=None,
)


@app.get("/healthz", tags=["service"], summary="Проверка работоспособности")
def healthz(db: Session = Depends(get_db)) -> dict[str, str]:
    """Возвращает состояние приложения и версию СУБД."""
    version = db.execute(text("SELECT version()")).scalar_one()
    return {
        "status": "ok",
        "database": version.split(" on ")[0],
    }


@app.get("/api/v1/rooms", tags=["catalog"], summary="Номерной фонд")
def list_rooms(db: Session = Depends(get_db)) -> list[dict]:
    """Каталог номеров из представления core.v_rate_card (без цен)."""
    rows = db.execute(
        text(
            """
            SELECT room_id, category_code, category_name, capacity
            FROM core.v_rate_card
            ORDER BY room_id
            LIMIT 100
            """
        )
    ).mappings()
    return [dict(row) for row in rows]
