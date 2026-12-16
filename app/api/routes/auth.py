"""Регистрация, вход, выход и профиль текущего пользователя."""

import hashlib
import ipaddress
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, current_user, require_csrf
from app.core.config import get_settings
from app.core.security.audit import log_event
from app.core.security.keys import blind_index, password_pepper, pii_cipher
from app.core.security.passwords import hash_password, verify_password
from app.core.security.sessions import revoke, start_session
from app.db.session import get_db
from app.models.session import LoginAttempt
from app.models.user import Role, User, UserStatus
from app.schemas.auth import AuthResponse, LoginRequest, RegisterRequest, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])
settings = get_settings()

_DUMMY_HASH: str | None = None


def _dummy_hash() -> str:
    """Хеш-заглушка: проверка пароля для несуществующего e-mail идёт столько же времени."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password("unused-password-for-timing", password_pepper())
    return _DUMMY_HASH


def _client_ip(request: Request) -> str:
    host = request.client.host if request.client else ""
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        # адрес неизвестен (например, ASGI-транспорт в тестах)
        return "0.0.0.0"


def _user_agent_hash(request: Request) -> bytes | None:
    agent = request.headers.get("user-agent")
    return hashlib.sha256(agent.encode("utf-8")).digest() if agent else None


def _profile(user: User) -> UserOut:
    cipher = pii_cipher()
    return UserOut(
        id=user.id,
        email=cipher.decrypt(
            user.email_enc, table="core.users", column="email", record_id=user.id
        ),
        full_name=cipher.decrypt(
            user.full_name_enc, table="core.users", column="full_name", record_id=user.id
        ),
        role=user.role.code,
        employee_scope=user.employee_scope,
    )


def _log_attempt(db: Session, email_hmac: bytes, request: Request, success: bool) -> None:
    db.add(
        LoginAttempt(
            email_hmac=email_hmac,
            ip=_client_ip(request),
            user_agent_hash=_user_agent_hash(request),
            success=success,
        )
    )
    db.commit()


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest, request: Request, db: Session = Depends(get_db)
) -> UserOut:
    idx = blind_index()
    email_hmac = idx(payload.email)

    if db.scalar(select(User.id).where(User.email_hmac == email_hmac)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "email already registered")

    role = db.scalar(select(Role).where(Role.code == "client"))
    if role is None:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "role not configured")

    user_id = uuid4()
    cipher = pii_cipher()

    def enc(value: str, column: str) -> bytes:
        return cipher.encrypt(value, table="core.users", column=column, record_id=user_id)

    user = User(
        id=user_id,
        role_id=role.id,
        email_hmac=email_hmac,
        email_enc=enc(str(payload.email), "email"),
        full_name_enc=enc(payload.full_name, "full_name"),
        phone_enc=enc(payload.phone, "phone") if payload.phone else None,
        phone_hmac=idx(payload.phone) if payload.phone else None,
        password_hash=hash_password(payload.password, password_pepper()),
        # Подтверждение e-mail на стенде не реализовано, поэтому статус сразу active.
        status=UserStatus.ACTIVE,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    log_event(
        db,
        action="auth.register",
        actor_user_id=user.id,
        actor_role=user.role.code,
        entity_schema="core",
        entity_table="users",
        entity_id=str(user.id),
        ip=_client_ip(request),
    )
    db.commit()
    return _profile(user)


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    email_hmac = blind_index()(payload.email)
    user = db.scalar(select(User).where(User.email_hmac == email_hmac))
    now = datetime.now(timezone.utc)

    if user is not None and user.locked_until is not None and user.locked_until > now:
        _log_attempt(db, email_hmac, request, False)
        log_event(
            db,
            action="auth.login",
            outcome="denied",
            actor_user_id=user.id,
            actor_role=user.role.code,
            ip=_client_ip(request),
            details={"reason": "locked"},
        )
        db.commit()
        raise HTTPException(status.HTTP_423_LOCKED, "account temporarily locked")

    stored_hash = user.password_hash if user is not None else _dummy_hash()
    valid = verify_password(payload.password, stored_hash, password_pepper()) and user is not None
    _log_attempt(db, email_hmac, request, valid)

    if not valid:
        if user is not None:
            user.failed_login_count += 1
            if user.failed_login_count >= settings.login_max_attempts:
                user.locked_until = now + timedelta(minutes=settings.login_lock_minutes)
        log_event(
            db,
            action="auth.login",
            outcome="denied",
            actor_user_id=user.id if user is not None else None,
            actor_role=user.role.code if user is not None else None,
            ip=_client_ip(request),
            details={"reason": "invalid_credentials"},
        )
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials")

    user.failed_login_count = 0
    user.locked_until = None
    log_event(
        db,
        action="auth.login",
        actor_user_id=user.id,
        actor_role=user.role.code,
        ip=_client_ip(request),
    )

    token, csrf, _ = start_session(
        db, user.id, _client_ip(request), request.headers.get("user-agent")
    )
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.session_ttl_minutes * 60,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return AuthResponse(user=_profile(user), csrf_token=csrf)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(ctx: AuthContext = Depends(require_csrf), db: Session = Depends(get_db)) -> Response:
    log_event(
        db,
        action="auth.logout",
        actor_user_id=ctx.user.id,
        actor_role=ctx.user.role.code,
    )
    revoke(db, ctx.session, "user logout")
    result = Response(status_code=status.HTTP_204_NO_CONTENT)
    result.delete_cookie(settings.session_cookie_name, path="/")
    return result


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)) -> UserOut:
    return _profile(user)
