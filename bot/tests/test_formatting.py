"""Тесты форматирования: обычный день, пустой день, пропуски полей,
HTML-экранирование, ISO-время и разбиение длинного текста."""

from datetime import date

from app.formatting import number_label, schedule_parts
from app.schedule import Lesson, parse_time

MON = date(2026, 11, 16)  # понедельник


def lesson(**overrides) -> Lesson:
    values = dict(
        number=1,
        subject="Математика",
        start="08:30",
        end="10:00",
        auditory="304",
        teacher="Иванов И. И.",
    )
    values.update(overrides)
    return Lesson(**values)


def test_ordinary_day():
    parts = schedule_parts("на сегодня", MON, [lesson()])
    assert len(parts) == 1
    text = parts[0]
    assert "📅 Расписание на сегодня — понедельник, 16 ноября" in text
    assert "Пар: 1 · первая в 08:30, последняя заканчивается в 10:00" in text
    assert "1️⃣ 08:30–10:00 · Математика" in text
    assert "\n    🚪 ауд. 304 · 👤 Иванов И. И." in text


def test_empty_day():
    assert schedule_parts("на сегодня", MON, []) == ["Сегодня пар нет 🎉"]
    assert schedule_parts("на завтра", MON, []) == ["Завтра пар нет 🎉"]


def test_tomorrow_header():
    text = schedule_parts("на завтра", MON, [lesson()])[0]
    assert text.startswith("📅 Расписание на завтра — понедельник, 16 ноября")


def test_missing_fields_are_skipped():
    text = schedule_parts(
        "на сегодня", MON, [lesson(auditory=None, teacher=None)]
    )[0]
    assert "🚪" not in text and "👤" not in text

    only_teacher = schedule_parts(
        "на сегодня", MON, [lesson(number=2, auditory=None)]
    )[0]
    assert "2️⃣ 08:30–10:00 · Математика\n    👤 Иванов И. И." in only_teacher

    no_time = schedule_parts(
        "на сегодня", MON, [lesson(start=None, end=None)]
    )[0]
    assert "1️⃣ Математика" in no_time
    assert "первая в" not in no_time


def test_number_emoji_and_plain_numbers():
    assert number_label(1) == "1️⃣"
    assert number_label(9) == "9️⃣"
    assert number_label(10) == "10."
    assert number_label(12) == "12."


def test_html_escaping():
    text = schedule_parts(
        "на сегодня",
        MON,
        [lesson(subject="<b>Химия</b>", auditory="404>", teacher="Смирнова & КО")],
    )[0]
    assert "&lt;b&gt;Химия&lt;/b&gt;" in text
    assert "ауд. 404&gt;" in text
    assert "Смирнова &amp; КО" in text
    assert "<b>Химия" not in text


def test_parse_time_variants():
    assert parse_time("08:30") == "08:30"
    assert parse_time("8:05") == "08:05"
    assert parse_time("08:30:00") == "08:30"
    assert parse_time(" 10:00 ") == "10:00"
    assert parse_time("2026-11-16T08:30:00") == "08:30"
    assert parse_time("2026-11-16T08:30:00+03:00", "Europe/Moscow") == "08:30"
    # 05:30 UTC = 08:30 по Москве
    assert parse_time("2026-11-16T05:30:00+00:00", "Europe/Moscow") == "08:30"
    assert parse_time("2026-11-16T05:30:00Z", "Europe/Moscow") == "08:30"
    # 08:30 UTC = 13:30 по Екатеринбургу
    assert parse_time("2026-11-16T08:30:00+00:00", "Asia/Yekaterinburg") == "13:30"
    assert parse_time("") is None
    assert parse_time(None) is None
    assert parse_time("восьмое занятие") is None


def test_long_message_split_by_lesson_boundaries():
    many = [
        lesson(
            number=n,
            subject=f"Предмет номер {n} и немного поясняющего текста про занятие",
        )
        for n in range(1, 61)
    ]
    parts = schedule_parts("на сегодня", MON, many)
    assert len(parts) > 1
    for part in parts:
        assert len(part) <= 4096
    assert parts[0].startswith("📅 Расписание на сегодня — понедельник, 16 ноября")
    joined = "\n".join(parts)
    for n in range(1, 61):
        assert f"Предмет номер {n}" in joined
    for part in parts[1:]:
        first_token = part.split(" ", 1)[0]
        assert first_token in {number_label(n) for n in range(1, 61)}
