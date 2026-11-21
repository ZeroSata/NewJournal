"""Тесты нормализации пар и вычисления «сегодня/завтра» возле полуночи."""

from datetime import date, datetime, timezone

from app.schedule import normalize_lessons, today_in_tz, tomorrow_in_tz


def test_moscow_before_midnight():
    # 23:30 по Москве 16-го ноября = 20:30 UTC
    now = datetime(2026, 11, 16, 20, 30, tzinfo=timezone.utc)
    assert today_in_tz("Europe/Moscow", now) == date(2026, 11, 16)
    assert tomorrow_in_tz("Europe/Moscow", now) == date(2026, 11, 17)


def test_moscow_after_midnight():
    # 00:30 по Москве 17-го ноября = 21:30 UTC 16-го
    now = datetime(2026, 11, 16, 21, 30, tzinfo=timezone.utc)
    assert today_in_tz("Europe/Moscow", now) == date(2026, 11, 17)
    assert tomorrow_in_tz("Europe/Moscow", now) == date(2026, 11, 18)


def test_yekaterinburg_before_midnight():
    # 23:30 по Екатеринбургу 16-го (+5) = 18:30 UTC
    now = datetime(2026, 11, 16, 18, 30, tzinfo=timezone.utc)
    assert today_in_tz("Asia/Yekaterinburg", now) == date(2026, 11, 16)
    assert tomorrow_in_tz("Asia/Yekaterinburg", now) == date(2026, 11, 17)


def test_yekaterinburg_after_midnight():
    # 00:30 по Екатеринбургу 17-го = 19:30 UTC 16-го
    now = datetime(2026, 11, 16, 19, 30, tzinfo=timezone.utc)
    assert today_in_tz("Asia/Yekaterinburg", now) == date(2026, 11, 17)
    assert tomorrow_in_tz("Asia/Yekaterinburg", now) == date(2026, 11, 18)


def test_naive_datetime_treated_as_utc():
    now = datetime(2026, 11, 16, 21, 30)  # без tzinfo — считаем UTC
    assert today_in_tz("Europe/Moscow", now) == date(2026, 11, 17)


def test_normalize_sorts_by_lesson_number():
    raw = [
        {"lesson": 3, "subject": "Физика", "started_at": "11:00", "finished_at": "12:30"},
        {"lesson": 1, "subject": "Математика", "started_at": "08:30", "finished_at": "10:00"},
        {"lesson": 2, "subject": "Химия"},
        {"not_a_lesson": True},
    ]
    lessons = normalize_lessons(raw)
    assert [item.number for item in lessons] == [1, 2, 3]
    assert lessons[0].start == "08:30" and lessons[0].end == "10:00"


def test_normalize_iso_time_converted_to_bot_tz():
    raw = [
        {
            "lesson": 1,
            "subject": "История",
            "started_at": "2026-11-16T05:30:00+00:00",  # 08:30 по Москве
            "finished_at": "2026-11-16T06:00:00+00:00",  # 09:00 по Москве
            "auditory": "12",
            "teacher": "Орлова О. О.",
        }
    ]
    lessons = normalize_lessons(raw, "Europe/Moscow")
    assert lessons[0].start == "08:30"
    assert lessons[0].end == "09:00"


def test_normalize_empty_entries_are_skipped():
    lessons = normalize_lessons([{}, {"lesson": "", "subject": ""}])
    assert lessons == []
