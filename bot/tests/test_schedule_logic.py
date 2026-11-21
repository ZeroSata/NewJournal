"""Тесты логики «пора ли слать»: окно 07:00–10:00, разные пояса,
повторная отправка в тот же день, догон после перезапуска, периоды отчётов."""

from datetime import date, datetime, timezone

from app.schedule import (
    extract_timezone,
    last_days_range,
    last_week_range,
    local_date,
    normalize_lessons,
    parse_deadline,
    should_send_morning,
    should_send_report,
)


def user(
    tz: str = "Europe/Moscow",
    morning_on: int = 1,
    report_on: int = 1,
    last_morning: str | None = None,
    last_report: str | None = None,
) -> dict:
    return {
        "tg_id": 1,
        "secret_blob": b"x",
        "tz": tz,
        "morning_on": morning_on,
        "report_on": report_on,
        "last_morning_date": last_morning,
        "last_report_date": last_report,
        "expired_notified_date": None,
        "created_at": "",
    }


# --- окно 07:00–10:00 -------------------------------------------------------------


def test_morning_window_moscow():
    # 07:30 по Москве 16-го
    assert should_send_morning(user(), datetime(2026, 11, 16, 4, 30, tzinfo=timezone.utc))
    # 09:59 по Москве — ещё в окне
    assert should_send_morning(user(), datetime(2026, 11, 16, 6, 59, tzinfo=timezone.utc))
    # ровно 10:00 — окно закончилось (не включительно)
    assert not should_send_morning(user(), datetime(2026, 11, 16, 7, 0, tzinfo=timezone.utc))
    # 13:00 по Москве
    assert not should_send_morning(user(), datetime(2026, 11, 16, 10, 0, tzinfo=timezone.utc))
    # ночь (03:30 по Москве)
    assert not should_send_morning(user(), datetime(2026, 11, 16, 0, 30, tzinfo=timezone.utc))


def test_morning_window_yekaterinburg():
    # 07:30 по Екатеринбургу 16-го (+5)
    assert should_send_morning(
        user(tz="Asia/Yekaterinburg"), datetime(2026, 11, 16, 2, 30, tzinfo=timezone.utc)
    )
    # 01:30 по Екатеринбургу
    assert not should_send_morning(
        user(tz="Asia/Yekaterinburg"), datetime(2026, 11, 15, 20, 30, tzinfo=timezone.utc)
    )
    # 10:05 по Екатеринбургу
    assert not should_send_morning(
        user(tz="Asia/Yekaterinburg"), datetime(2026, 11, 16, 5, 5, tzinfo=timezone.utc)
    )


def test_same_day_no_repeat():
    moment = datetime(2026, 11, 16, 4, 30, tzinfo=timezone.utc)  # 07:30 MSK, 16 ноября
    fresh = user()
    assert should_send_morning(fresh, moment)
    # после отправки в тот же день — больше не шлём
    sent = user(last_morning="2026-11-16")
    assert not should_send_morning(sent, moment)


def test_catch_up_after_restart():
    # вчерашняя отметка + пользователь внутри окна → отправляем (догон после перезапуска)
    moment = datetime(2026, 11, 16, 4, 30, tzinfo=timezone.utc)
    assert should_send_morning(user(last_morning="2026-11-15"), moment)
    # а если отметка уже сегодняшняя — нет
    assert not should_send_morning(user(last_morning="2026-11-16"), moment)


def test_morning_disabled():
    assert not should_send_morning(
        user(morning_on=0), datetime(2026, 11, 16, 4, 30, tzinfo=timezone.utc)
    )


# --- недельный отчёт ---------------------------------------------------------------


def test_report_only_on_monday():
    monday = datetime(2026, 11, 16, 4, 30, tzinfo=timezone.utc)  # понедельник 07:30 MSK
    tuesday = datetime(2026, 11, 17, 4, 30, tzinfo=timezone.utc)
    assert should_send_report(user(), monday)
    assert not should_send_report(user(), tuesday)
    # в понедельник, но отчёт уже отправлен
    assert not should_send_report(user(last_report="2026-11-16"), monday)
    # выключен
    assert not should_send_report(user(report_on=0), monday)


# --- периоды --------------------------------------------------------------------------


def test_last_week_range():
    # понедельник 16-го → прошлая неделя 9–15 ноября
    assert last_week_range(date(2026, 11, 16)) == (date(2026, 11, 9), date(2026, 11, 15))
    # воскресенье 22-го → всё ещё прошлая неделя 9–15 ноября
    assert last_week_range(date(2026, 11, 22)) == (date(2026, 11, 9), date(2026, 11, 15))


def test_last_days_range():
    assert last_days_range(date(2026, 11, 16), 7) == (date(2026, 11, 10), date(2026, 11, 16))


def test_local_date_with_offset():
    # 21:30 UTC = 00:30 17-го по Москве, +1 день → 18-е
    assert (
        local_date("Europe/Moscow", datetime(2026, 11, 16, 21, 30, tzinfo=timezone.utc), 1)
        == date(2026, 11, 18)
    )


# --- защитный разбор city_data ------------------------------------------------------------


def test_extract_timezone_variants():
    assert extract_timezone({"time_zone": "Asia/Yekaterinburg"}) == "Asia/Yekaterinburg"
    assert extract_timezone({"timezone": "Europe/Moscow"}) == "Europe/Moscow"
    assert extract_timezone({"timeZoneName": "Europe/Kaliningrad"}) == "Europe/Kaliningrad"
    # вложенный словарь
    assert extract_timezone({"city": {"name": "Москва", "time_zone": "Europe/Moscow"}}) == "Europe/Moscow"
    # невалидное значение не ломает разбор
    assert extract_timezone({"time_zone": "Mars/Olympus"}) is None
    assert extract_timezone({"time_zone": 5}) is None
    assert extract_timezone({"name": "Москва"}) is None
    assert extract_timezone(None) is None
    assert extract_timezone("Москва") is None


def test_parse_deadline_variants():
    moment, has_time = parse_deadline("2026-11-20 23:59")
    assert moment == datetime(2026, 11, 20, 23, 59) and has_time
    moment, has_time = parse_deadline("2026-11-20")
    assert moment == datetime(2026, 11, 20) and not has_time
    moment, has_time = parse_deadline("20.11.2026 12:00")
    assert moment == datetime(2026, 11, 20, 12, 0) and has_time
    moment, has_time = parse_deadline("2026-11-20T23:59:00")
    assert moment == datetime(2026, 11, 20, 23, 59) and has_time
    assert parse_deadline(None) == (None, False)
    assert parse_deadline("скоро") == (None, False)


# --- нормализация пар ----------------------------------------------------------------------


def test_normalize_sorts_by_lesson():
    raw = [
        {"lesson": 3, "subject_name": "Физика", "started_at": "11:00", "finished_at": "12:30"},
        {"lesson": 1, "subject_name": "Математика", "started_at": "08:30", "finished_at": "10:00"},
        {"lesson": 2, "subject_name": "Химия"},
        {"not_a_lesson": True},
    ]
    lessons = normalize_lessons(raw)
    assert [item.number for item in lessons] == [1, 2, 3]
    assert lessons[0].start == "08:30" and lessons[0].end == "10:00"
    assert lessons[0].subject == "Математика"


def test_normalize_iso_time_converted_to_bot_tz():
    raw = [
        {
            "lesson": 1,
            "subject_name": "История",
            "started_at": "2026-11-16T05:30:00+00:00",  # 08:30 по Москве
            "finished_at": "2026-11-16T06:00:00+00:00",  # 09:00 по Москве
            "room_name": "12",
            "teacher_name": "Орлова О. О.",
        }
    ]
    lessons = normalize_lessons(raw, "Europe/Moscow")
    assert lessons[0].start == "08:30"
    assert lessons[0].end == "09:00"
    assert lessons[0].auditory == "12"
    assert lessons[0].teacher == "Орлова О. О."


def test_normalize_empty_entries_are_skipped():
    assert normalize_lessons([{}, {"lesson": "", "subject_name": ""}]) == []
