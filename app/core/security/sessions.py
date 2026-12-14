"""Выдача, проверка и отзыв серверных сессий."""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.session import UserSession

settings = get_settings()


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def start_session(
    db: Session,
    user_id,
    ip: str | None,
    user_agent: str | None,
) -> tuple[str, str, UserSession]:
    """Создаёт сессию и возвращает (cookie-токен, CSRF-токен, запись)."""
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)

    row = UserSession(
        user_id=user_id,
        refresh_token_hash=hash_token(token),
        csrf_token_hash=hash_token(csrf),
        ip=ip,
        user_agent_hash=(
            hashlib.sha256(user_agent.encode("utf-8")).digest() if user_agent else None
        ),
        expires_at=now + timedelta(minutes=settings.session_ttl_minutes),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return token, csrf, row


def find_session(db: Session, token: str) -> UserSession | None:
    stmt = select(UserSession).where(
        UserSession.refresh_token_hash == hash_token(token),
        UserSession.revoked_at.is_(None),
        UserSession.expires_at > datetime.now(timezone.utc),
    )
    return db.scalar(stmt)


def revoke(db: Session, row: UserSession, reason: str) -> None:
    row.revoked_at = datetime.now(timezone.utc)
    row.revoke_reason = reason
    db.commit()


def touch(db: Session, row: UserSession) -> None:
    now = datetime.now(timezone.utc)
    if (now - row.last_seen_at).total_seconds() > 300:
        row.last_seen_at = now
        db.commit()


def check_csrf(row: UserSession, token: str | None) -> bool:
    if not token:
        return False
    return secrets.compare_digest(hash_token(token), row.csrf_token_hash)
