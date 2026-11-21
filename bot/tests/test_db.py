"""Тесты хранилища: CRUD, переключатели, отметки рассылок, удаление при /logout."""

import pytest

from app.db import Database


@pytest.fixture
async def db(tmp_path):
    database = Database(tmp_path / "bot.db")
    await database.connect()
    yield database
    await database.close()


async def test_upsert_and_get(db):
    blob = b"\x01\x02secret"
    await db.upsert_user(100, blob, "Europe/Moscow")
    user = await db.get_user(100)
    assert user is not None
    assert user["tg_id"] == 100
    assert user["secret_blob"] == blob
    assert user["tz"] == "Europe/Moscow"
    assert user["morning_on"] == 1
    assert user["report_on"] == 1
    assert user["last_morning_date"] is None


async def test_upsert_second_time_preserves_toggles(db):
    await db.upsert_user(100, b"blob-1", "Europe/Moscow")
    await db.set_report_on(100, False)
    await db.mark_morning_sent(100, "2026-11-16")
    await db.mark_expired_notified(100, "2026-11-16")

    # повторный вход: новые токены, пояс; переключатели сохраняются, «сессия истекла» сбрасывается
    await db.upsert_user(100, b"blob-2", "Asia/Yekaterinburg")
    user = await db.get_user(100)
    assert user["secret_blob"] == b"blob-2"
    assert user["tz"] == "Asia/Yekaterinburg"
    assert user["report_on"] == 0
    assert user["last_morning_date"] == "2026-11-16"
    assert user["expired_notified_date"] is None


async def test_marks_and_toggles(db):
    await db.upsert_user(200, b"blob", "Europe/Moscow")
    await db.set_morning_on(200, False)
    await db.set_report_on(200, True)
    await db.set_tz(200, "Asia/Yekaterinburg")
    await db.mark_morning_sent(200, "2026-11-16")
    await db.mark_report_sent(200, "2026-11-16")
    user = await db.get_user(200)
    assert user["morning_on"] == 0
    assert user["report_on"] == 1
    assert user["tz"] == "Asia/Yekaterinburg"
    assert user["last_morning_date"] == "2026-11-16"
    assert user["last_report_date"] == "2026-11-16"


async def test_logout_deletes_everything(db):
    await db.upsert_user(300, b"blob", "Europe/Moscow")
    await db.mark_morning_sent(300, "2026-11-16")
    assert await db.count_users() == 1
    assert await db.delete_user(300) is True
    assert await db.get_user(300) is None
    assert await db.all_users() == []
    assert await db.count_users() == 0
    # повторный /logout: удалять больше нечего
    assert await db.delete_user(300) is False


async def test_all_users(db):
    await db.upsert_user(1, b"b1", "Europe/Moscow")
    await db.upsert_user(2, b"b2", "Asia/Yekaterinburg")
    users = await db.all_users()
    assert sorted(user["tg_id"] for user in users) == [1, 2]


async def test_update_secret(db):
    await db.upsert_user(400, b"old", "Europe/Moscow")
    await db.update_secret(400, b"new")
    assert (await db.get_user(400))["secret_blob"] == b"new"
