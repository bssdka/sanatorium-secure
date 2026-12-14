"""Конфигурация приложения: читается из переменных окружения и .env."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "ИС «Санаторно-курортный комплекс»"
    environment: str = "development"
    debug: bool = True
    secret_key: str = "dev-only-change-me"

    database_url: str = "postgresql+psycopg://postgres@127.0.0.1:5433/sanatorium"
    db_echo: bool = False

    # Ключи шифрования: hex-строка на 32 байта.
    # Пустое значение допустимо только на стенде — ключ выводится из SECRET_KEY.
    pii_key: str = ""
    index_key: str = ""
    password_pepper: str = ""

    session_cookie_name: str = "sid"
    session_ttl_minutes: int = 30
    cookie_secure: bool = False

    login_max_attempts: int = 5
    login_lock_minutes: int = 15
    rate_limit_per_minute: int = 60


@lru_cache
def get_settings() -> Settings:
    return Settings()
