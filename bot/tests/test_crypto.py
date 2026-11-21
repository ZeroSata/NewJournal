"""Тесты шифрования: roundtrip, неверный ключ, отсутствие открытого текста в blob."""

import pytest

from app.crypto import CryptoError, SecretVault, generate_key


def test_roundtrip():
    vault = SecretVault(generate_key())
    secret = {
        "access_token": "tok-1",
        "refresh_token": "tok-2",
        "username": "student",
    }
    blob = vault.encrypt(secret)
    assert vault.decrypt(blob) == secret


def test_wrong_key_raises_crypto_error():
    blob = SecretVault(generate_key()).encrypt({"access_token": "tok-1"})
    other_vault = SecretVault(generate_key())
    with pytest.raises(CryptoError):
        other_vault.decrypt(blob)


def test_broken_key_data_raises():
    vault = SecretVault(generate_key())
    with pytest.raises(CryptoError):
        vault.decrypt(b"not-a-fernet-token")


def test_blob_has_no_plaintext():
    secret = {"access_token": "VERY-SECRET-TOKEN", "password": "very-secret-password"}
    blob = SecretVault(generate_key()).encrypt(secret)
    raw = bytes(blob)
    assert b"VERY-SECRET-TOKEN" not in raw
    assert b"very-secret-password" not in raw
    assert b"access_token" not in raw


def test_unicode_and_nested_data():
    vault = SecretVault(generate_key())
    secret = {"username": "студент_01", "nested": {"tz": "Europe/Moscow", "n": 42}}
    assert vault.decrypt(vault.encrypt(secret)) == secret
