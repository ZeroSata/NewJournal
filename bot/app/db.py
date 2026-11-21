"""SQLite-хранилище пользователей (aiosqlite, файл bot/data/bot.db).

В таблице users нет ни имени, ни группы, ни истории расписаний: только
Telegram id, шифроб blob с токенами, пояс и переключатели рассылок.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import aiosqlite

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    tg_id                 INTEGER PRIMARY KEY,
    secret_blob           BLOB NOT NULL,
    tz                    TEXT NOT NULL,
    morning_on            INTEGER NOT NULL DEFAULT 1,
    report_on             INTEGER NOT NULL DEFAULT 1,
    last_morning_date     TEXT,
    last_report_date      TEXT,
    expired_notified_date TEXT,
    created_at            TEXT NOT NULL
);
"""

USER_FIELDS = (
    "tg_id",
    "secret_blob",
    "tz",
    "morning_on",
    "report_on",
    "last_morning_date",
    "last_report_date",
    "expired_notified_date",
    "created_at",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self._path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute(_SCHEMA)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    def _conn_required(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database.connect() не был вызван")
        return self._conn

    @staticmethod
    def _row_to_user(row: aiosqlite.Row | None) -> dict | None:
        if row is None:
            return None
        return {field: row[field] for field in USER_FIELDS}

    # --- основные операции --------------------------------------------------

    async def upsert_user(self, tg_id: int, secret_blob: bytes, tz: str) -> None:
        """Создать/обновить пользователя при подключении или перелогине.

        Переключатели рассылок и отметки об отправке сохраняются; признак
        «сессия истекла» сбрасывается.
        """
        conn = self._conn_required()
        await conn.execute(
            """
            INSERT INTO users (tg_id, secret_blob, tz, morning_on, report_on, created_at)
            VALUES (?, ?, ?, 1, 1, ?)
            ON CONFLICT(tg_id) DO UPDATE SET
                secret_blob = excluded.secret_blob,
                tz = excluded.tz,
                expired_notified_date = NULL
            """,
            (tg_id, secret_blob, tz, _now_iso()),
        )
        await conn.commit()

    async def get_user(self, tg_id: int) -> dict | None:
        cursor = await self._conn_required().execute(
            "SELECT * FROM users WHERE tg_id = ?", (tg_id,)
        )
        row = await cursor.fetchone()
        await cursor.close()
        return self._row_to_user(row)

    async def all_users(self) -> list[dict]:
        cursor = await self._conn_required().execute("SELECT * FROM users")
        rows = await cursor.fetchall()
        await cursor.close()
        return [user for user in map(self._row_to_user, rows) if user is not None]

    async def delete_user(self, tg_id: int) -> bool:
        """/logout или заблокировал бота: строка удаляется целиком."""
        cursor = await self._conn_required().execute(
            "DELETE FROM users WHERE tg_id = ?", (tg_id,)
        )
        await self._conn_required().commit()
        return cursor.rowcount > 0

    async def count_users(self) -> int:
        cursor = await self._conn_required().execute("SELECT COUNT(*) FROM users")
        row = await cursor.fetchone()
        await cursor.close()
        return int(row[0]) if row else 0

    # --- точечные обновления --------------------------------------------------

    async def update_secret(self, tg_id: int, secret_blob: bytes) -> None:
        """Сохранить свежие токены после refresh/перелогина."""
        conn = self._conn_required()
        await conn.execute(
            "UPDATE users SET secret_blob = ? WHERE tg_id = ?", (secret_blob, tg_id)
        )
        await conn.commit()

    async def set_tz(self, tg_id: int, tz: str) -> None:
        conn = self._conn_required()
        await conn.execute("UPDATE users SET tz = ? WHERE tg_id = ?", (tz, tg_id))
        await conn.commit()

    async def set_morning_on(self, tg_id: int, enabled: bool) -> None:
        conn = self._conn_required()
        await conn.execute(
            "UPDATE users SET morning_on = ? WHERE tg_id = ?", (int(enabled), tg_id)
        )
        await conn.commit()

    async def set_report_on(self, tg_id: int, enabled: bool) -> None:
        conn = self._conn_required()
        await conn.execute(
            "UPDATE users SET report_on = ? WHERE tg_id = ?", (int(enabled), tg_id)
        )
        await conn.commit()

    async def mark_morning_sent(self, tg_id: int, day_iso: str) -> None:
        conn = self._conn_required()
        await conn.execute(
            "UPDATE users SET last_morning_date = ? WHERE tg_id = ?", (day_iso, tg_id)
        )
        await conn.commit()

    async def mark_report_sent(self, tg_id: int, day_iso: str) -> None:
        conn = self._conn_required()
        await conn.execute(
            "UPDATE users SET last_report_date = ? WHERE tg_id = ?", (day_iso, tg_id)
        )
        await conn.commit()

    async def mark_expired_notified(self, tg_id: int, day_iso: str) -> None:
        conn = self._conn_required()
        await conn.execute(
            "UPDATE users SET expired_notified_date = ? WHERE tg_id = ?",
            (day_iso, tg_id),
        )
        await conn.commit()
