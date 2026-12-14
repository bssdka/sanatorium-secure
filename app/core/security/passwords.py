"""Хеширование паролей: Argon2id с серверным «перцем»."""

import hmac
from hashlib import sha256

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher(
    time_cost=2,
    memory_cost=19456,
    parallelism=1,
    hash_len=32,
    salt_len=16,
)


def _mix(password: str, pepper: str) -> str:
    return hmac.new(pepper.encode("utf-8"), password.encode("utf-8"), sha256).hexdigest()


def hash_password(password: str, pepper: str) -> str:
    return _hasher.hash(_mix(password, pepper))


def verify_password(password: str, stored: str, pepper: str) -> bool:
    try:
        return _hasher.verify(stored, _mix(password, pepper))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(stored: str) -> bool:
    try:
        return _hasher.check_needs_rehash(stored)
    except InvalidHashError:
        return True
