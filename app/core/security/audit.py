"""Запись событий в журнал аудита (audit.events)."""

import json

from sqlalchemy import text
from sqlalchemy.orm import Session

_INSERT = text(
    """
    INSERT INTO audit.events
        (request_id, actor_user_id, actor_role, action, entity_schema,
         entity_table, entity_id, outcome, ip, details)
    VALUES
        (:request_id, :actor_user_id, :actor_role, :action, :entity_schema,
         :entity_table, :entity_id, :outcome, :ip, CAST(:details AS jsonb))
    """
)


def log_event(
    db: Session,
    *,
    action: str,
    outcome: str = "success",
    actor_user_id=None,
    actor_role: str | None = None,
    entity_schema: str | None = None,
    entity_table: str | None = None,
    entity_id: str | None = None,
    ip: str | None = None,
    details: dict | None = None,
) -> None:
    """Добавляет запись в журнал. Транзакцию фиксирует вызывающий код."""
    db.execute(
        _INSERT,
        {
            "request_id": None,
            "actor_user_id": actor_user_id,
            "actor_role": actor_role,
            "action": action,
            "entity_schema": entity_schema,
            "entity_table": entity_table,
            "entity_id": entity_id,
            "outcome": outcome,
            "ip": ip,
            "details": json.dumps(details or {}, ensure_ascii=False),
        },
    )
