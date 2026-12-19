"""Модульные тесты подсистемы ИБ: пароли, шифрование полей, слепой индекс."""

import pytest

from app.core.security.crypto import BlindIndex, FieldCipher, load_key
from app.core.security.passwords import hash_password, needs_rehash, verify_password

KEY = load_key("", "unit-test-secret", "pii")


def test_password_hash_and_verify():
    stored = hash_password("CorrectHorseBattery1", "pepper")
    assert stored.startswith("$argon2id$")
    assert verify_password("CorrectHorseBattery1", stored, "pepper")
    assert not verify_password("wrong-password", stored, "pepper")
    assert not verify_password("CorrectHorseBattery1", stored, "other-pepper")
    assert not needs_rehash(stored)


def test_password_hash_is_salted():
    first = hash_password("same-password", "pepper")
    second = hash_password("same-password", "pepper")
    assert first != second


def test_cipher_roundtrip():
    cipher = FieldCipher(KEY)
    blob = cipher.encrypt("Иванов Иван", table="core.users", column="full_name", record_id="id-1")
    assert blob[:1] == b"\x01"
    assert "Иванов".encode("utf-8") not in blob
    assert cipher.decrypt(
        blob, table="core.users", column="full_name", record_id="id-1"
    ) == "Иванов Иван"


def test_cipher_bound_to_cell():
    cipher = FieldCipher(KEY)
    blob = cipher.encrypt("secret", table="core.users", column="email", record_id="id-1")
    with pytest.raises(Exception):
        cipher.decrypt(blob, table="core.users", column="email", record_id="id-2")
    with pytest.raises(Exception):
        cipher.decrypt(blob, table="core.users", column="phone", record_id="id-1")


def test_blind_index_deterministic_and_normalized():
    index = BlindIndex(b"k" * 32)
    assert index("Ivan@Example.com ") == index("ivan@example.com")
    assert len(index("x@y.ru")) == 32
    assert index("a@b.ru") != index("a@c.ru")
