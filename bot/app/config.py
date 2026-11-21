"""Конфигурация бота: чтение .env (python-dotenv) и валидация значений.

Файл .env ищется в текущем каталоге, в bot/ и в корне репозитория.
При отсутствии обязательной переменной бот не стартует с понятной ошибкой.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import load_dotenv
from zoneinfo import ZoneInfo

# Публичный application_key официального веб-приложения журнала.
# Значение взято из открытых источников; можно переопределить через
# переменную APPLICATION_KEY (сверьте с frontend/src/api/constants.js).
DEFAULT_APPLICATION_KEY = (
    "6a56a5df2667e65aab73ce76d1dd737f7d1faef9c52e8b8c55ac75f565d8e8a6"
)

JOURNAL_BASE_URL = "https://msapi.top-academy.ru/api/v2"


class ConfigError(Exception):
    """Понятная ошибка конфигурации: выводится при старте без трейсбека."""


@dataclass(frozen=True)
class Config:
    bot_token: str
    encryption_key: bytes
    default_tz: str
    store_password: bool
    admin_id: int | None
    application_key: str
    db_path: Path
    journal_base_url: str = JOURNAL_BASE_URL
    journal_timeout: float = 45.0


def _find_env_files() -> list[Path]:
    here = Path(__file__).resolve()
    candidates = [
        Path.cwd() / ".env",
        Path.cwd() / "bot" / ".env",
        here.parents[1] / ".env",  # bot/.env
        here.parents[2] / ".env",  # корень репозитория
    ]
    seen: set[Path] = set()
    result: list[Path] = []
    for path in candidates:
        if path in seen:
            continue
        seen.add(path)
        if path.is_file():
            result.append(path)
    return result


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigError(
            f"Обязательная переменная {name} не задана — заполните .env "
            "(шаблон: bot/.env.example)"
        )
    return value


def _parse_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    value = raw.strip().lower()
    if value in ("1", "true", "yes", "да", "on"):
        return True
    if value in ("0", "false", "no", "нет", "off"):
        return False
    raise ConfigError(f"{name}: ожидается true/false, получено {raw!r}")


def load_config(env_file: Path | None = None) -> Config:
    for path in [env_file] if env_file else _find_env_files():
        load_dotenv(path, override=False)

    bot_token = _required("TELEGRAM_BOT_TOKEN")

    key_raw = _required("ENCRYPTION_KEY")
    try:
        Fernet(key_raw.encode())
    except (ValueError, TypeError) as exc:
        raise ConfigError(
            "ENCRYPTION_KEY: это не ключ Fernet. Сгенерируйте новый:\n"
            '  python -c "from cryptography.fernet import Fernet; '
            'print(Fernet.generate_key().decode())"'
        ) from exc

    default_tz = (os.getenv("DEFAULT_TZ") or "Europe/Moscow").strip()
    try:
        ZoneInfo(default_tz)
    except Exception as exc:
        raise ConfigError(
            f"DEFAULT_TZ: неизвестный часовой пояс {default_tz!r}"
        ) from exc

    store_password = _parse_bool("STORE_PASSWORD", default=False)

    admin_raw = (os.getenv("ADMIN_ID") or "").strip()
    admin_id: int | None = None
    if admin_raw:
        try:
            admin_id = int(admin_raw)
        except ValueError as exc:
            raise ConfigError(
                f"ADMIN_ID: ожидается Telegram chat id (число), получено {admin_raw!r}"
            ) from exc

    application_key = (os.getenv("APPLICATION_KEY") or DEFAULT_APPLICATION_KEY).strip()

    db_path_raw = (os.getenv("BOT_DB_PATH") or "").strip()
    if db_path_raw:
        db_path = Path(db_path_raw)
    else:
        db_path = Path(__file__).resolve().parents[1] / "data" / "bot.db"

    timeout_raw = (os.getenv("JOURNAL_TIMEOUT") or "").strip()
    journal_timeout = 45.0
    if timeout_raw:
        try:
            journal_timeout = float(timeout_raw)
        except ValueError as exc:
            raise ConfigError(
                f"JOURNAL_TIMEOUT: ожидается число секунд, получено {timeout_raw!r}"
            ) from exc

    return Config(
        bot_token=bot_token,
        encryption_key=key_raw.encode(),
        default_tz=default_tz,
        store_password=store_password,
        admin_id=admin_id,
        application_key=application_key,
        db_path=db_path,
        journal_timeout=journal_timeout,
    )
