"""Точка входа приложения FastAPI."""

from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.routes import auth, billing, bookings, medical, nutrition
from app.core.config import get_settings
from app.db.session import get_db
from app.web.routes import router as web_router

settings = get_settings()
BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(
    title=settings.app_name,
    version="0.2.0",
    docs_url="/docs" if settings.debug else None,
    redoc_url=None,
)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

app.include_router(auth.router, prefix="/api/v1")
app.include_router(billing.router, prefix="/api/v1")
app.include_router(bookings.router, prefix="/api/v1")
app.include_router(medical.router, prefix="/api/v1")
app.include_router(nutrition.router, prefix="/api/v1")
app.include_router(web_router)


@app.get("/healthz", tags=["service"], summary="Проверка работоспособности")
def healthz(db: Session = Depends(get_db)) -> dict[str, str]:
    version = db.execute(text("SELECT version()")).scalar_one()
    return {"status": "ok", "database": version.split(" on ")[0]}


@app.get("/api/v1/rooms", tags=["catalog"], summary="Номерной фонд")
def list_rooms(db: Session = Depends(get_db)) -> list[dict]:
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
