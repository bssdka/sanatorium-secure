"""Готовые к использованию криптопримитивы приложения."""

from functools import lru_cache

from app.core.config import get_settings
from app.core.security.crypto import BlindIndex, FieldCipher, load_key

_settings = get_settings()


@lru_cache
def pii_cipher() -> FieldCipher:
    return FieldCipher(load_key(_settings.pii_key, _settings.secret_key, "pii"))


@lru_cache
def blind_index() -> BlindIndex:
    return BlindIndex(load_key(_settings.index_key, _settings.secret_key, "index"))


@lru_cache
def password_pepper() -> str:
    return _settings.password_pepper or _settings.secret_key
