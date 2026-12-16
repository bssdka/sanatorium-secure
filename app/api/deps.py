"""Зависимости FastAPI: текущий пользователь, CSRF, проверка ролей."""

import ipaddress
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security.sessions import check_csrf, find_session, touch
from app.db.session import get_db
from app.models.session import UserSession
from app.models.user import User, UserStatus

settings = get_settings()


def client_ip(request: Request) -> str | None:
    """IP клиента или None, если адрес не определить."""
    host = request.client.host if request.client else ""
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return None


@dataclass(slots=True)
class AuthContext:
    user: User
    session: UserSession


def get_auth(request: Request, db: Session = Depends(get_db)) -> AuthContext:
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required")

    row = find_session(db, token)
    if row is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "session expired")

    user = db.get(User, row.user_id)
    if user is None or user.status != UserStatus.ACTIVE:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required")

    touch(db, row)
    return AuthContext(user=user, session=row)


def current_user(ctx: AuthContext = Depends(get_auth)) -> User:
    return ctx.user


def require_csrf(request: Request, ctx: AuthContext = Depends(get_auth)) -> AuthContext:
    if not check_csrf(ctx.session, request.headers.get("X-CSRF-Token")):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "csrf token missing or invalid")
    return ctx


def require(*role_codes: str, scope: str | None = None):
    """Проверка роли и, для сотрудников, области ответственности."""

    def dependency(user: User = Depends(current_user)) -> User:
        if user.role.code not in role_codes:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
        if scope is not None and user.employee_scope != scope:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
        return user

    return dependency
