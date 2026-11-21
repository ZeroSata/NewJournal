"""Шифрование секретов пользователей: только Fernet (никакой «самодельной» криптографии).

В SQLite лежит только шифроб blob (secret_blob); в открытом виде пароли
и токены нигде не сохраняются и не логируются.
"""

from __future__ import annotations

import json

from cryptography.fernet import Fernet, InvalidToken


class CryptoError(Exception):
    """Не удалось расшифровать секрет (обычно ключ в .env не подходит к данным в базе)."""


def generate_key() -> bytes:
    return Fernet.generate_key()


class SecretVault:
    def __init__(self, key: bytes) -> None:
        self._fernet = Fernet(key)

    def encrypt(self, data: dict) -> bytes:
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return self._fernet.encrypt(payload)

    def decrypt(self, blob: bytes) -> dict:
        try:
            payload = self._fernet.decrypt(bytes(blob))
        except InvalidToken as exc:
            raise CryptoError(
                "не удалось расшифровать секрет: ключ шифрования не подходит к данным"
            ) from exc
        try:
            data = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CryptoError("секрет повреждён") from exc
        return data if isinstance(data, dict) else {}
