"""Конфигурация приложения: читается из переменных окружения и .env."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Настройки приложения.

    Секреты в коде не хранятся: значения приходят из .env или окружения.
    Атрибуты с префиксом ``db_`` задают строки подключения по доменам —
    каждый домен работает через отдельную роль СУБД (см. docs/04-database.md).
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Общие ---
    app_name: str = "ИС «Санаторно-курортный комплекс»"
    environment: str = "development"
    debug: bool = True
    secret_key: str = "dev-only-change-me"

    # --- Подключение к БД ---
    # На этапе 2 используется одна строка; на этапе 4 появятся отдельные
    # пулы для med/fin/catering/audit с собственными ролями.
    database_url: str = "postgresql+psycopg://postgres@127.0.0.1:5433/sanatorium"
    db_echo: bool = False

    # --- Сессии ---
    session_cookie_name: str = "__Host-sid"
    session_ttl_minutes: int = 30
    refresh_ttl_days: int = 14

    # --- Защита ---
    login_max_attempts: int = 5
    login_lock_minutes: int = 15
    rate_limit_per_minute: int = 60


@lru_cache
def get_settings() -> Settings:
    """Возвращает единственный экземпляр настроек (кэшируется)."""
    return Settings()
