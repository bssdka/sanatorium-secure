"""Шифрование полей: AES-256-GCM и слепой индекс HMAC-SHA256.

Формат шифротекста: version (1) | nonce (12) | ciphertext | tag (16).
AAD привязывает значение к конкретной ячейке таблицы.
"""

import base64
import hashlib
import hmac
import os
import unicodedata

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

KEY_VERSION = 1
NONCE_SIZE = 12


def load_key(raw: str, secret: str, label: str) -> bytes:
    """Возвращает ключ длиной 32 байта.

    Если ключ задан в окружении (hex или base64) — используется он,
    иначе значение выводится из SECRET_KEY. Второй вариант допустим
    только на стенде: разные ключи для доменов обязательны в эксплуатации.
    """
    if raw:
        try:
            key = bytes.fromhex(raw)
        except ValueError:
            key = base64.b64decode(raw)
        if len(key) != 32:
            raise ValueError(f"{label}: ожидается ключ длиной 32 байта")
        return key

    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"sanatorium",
        info=label.encode("utf-8"),
    ).derive(secret.encode("utf-8"))


def normalize(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().lower()


class FieldCipher:
    """Шифрование отдельных значений с привязкой к месту хранения."""

    def __init__(self, key: bytes) -> None:
        self._aead = AESGCM(key)

    @staticmethod
    def _aad(table: str, column: str, record_id: object, version: int) -> bytes:
        return f"{table}.{column}|{record_id}|{version}".encode("utf-8")

    def encrypt(self, value: str, *, table: str, column: str, record_id: object) -> bytes:
        nonce = os.urandom(NONCE_SIZE)
        aad = self._aad(table, column, record_id, KEY_VERSION)
        payload = self._aead.encrypt(nonce, value.encode("utf-8"), aad)
        return bytes([KEY_VERSION]) + nonce + payload

    def decrypt(self, blob: bytes, *, table: str, column: str, record_id: object) -> str:
        version = blob[0]
        nonce = blob[1 : 1 + NONCE_SIZE]
        aad = self._aad(table, column, record_id, version)
        plain = self._aead.decrypt(nonce, blob[1 + NONCE_SIZE :], aad)
        return plain.decode("utf-8")


class BlindIndex:
    """Детерминированный индекс: позволяет искать по зашифрованному полю."""

    def __init__(self, key: bytes) -> None:
        self._key = key

    def __call__(self, value: str) -> bytes:
        data = normalize(value).encode("utf-8")
        return hmac.new(self._key, data, hashlib.sha256).digest()
