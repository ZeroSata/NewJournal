"""Расписание и время: нормализация пар, пояса, окна рассылки, периоды отчётов.

Все функции «пора ли слать» чистые: на вход словарь-пользователь из базы
и момент UTC, на выход boolean. Пояс берётся у пользователя (IANA-имя),
«сегодня» считается в его поясе, а не на сервере.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

_HHMM = re.compile(r"^(?P<hours>\d{1,2}):(?P<minutes>\d{2})(?::\d{2})?$")

# Окно утренней рассылки: 07:00–10:00 по локальному времени пользователя
# (окно в 3 часа нужно, чтобы после перезапуска бота рассылка догоняла).
MORNING_WINDOW_START = time(7, 0)
MORNING_WINDOW_END = time(10, 0)  # не включительно


@dataclass(frozen=True)
class Lesson:
    """Одна пара в приведённом виде."""

    number: int | None
    subject: str
    start: str | None  # "HH:mm"
    end: str | None  # "HH:mm"
    auditory: str | None
    teacher: str | None


# --- пояса ------------------------------------------------------------------


def validate_tz(name: str) -> str:
    """Проверить IANA-имя пояса (zoneinfo). Бросает ValueError."""
    stripped = name.strip()
    if not stripped:
        raise ValueError("пустое имя часового пояса")
    try:
        ZoneInfo(stripped)
    except Exception as exc:
        raise ValueError(f"неизвестный часовой пояс: {stripped!r}") from exc
    return stripped


def extract_timezone(city_data: object) -> str | None:
    """Защитно достать IANA-имя пояса из city_data (формат ответа не гарантирован).

    Ищем на любом уровне вложенности ключи вида timezone/time_zone/tz;
    значение должно валидно разбираться через zoneinfo, иначе None.
    """
    if not isinstance(city_data, dict):
        return None
    wanted = {"timezone", "tz", "timezonename", "timezonename_", "utcoffsetname"}
    for key, value in city_data.items():
        normalized = str(key).lower().replace("_", "")
        if normalized in wanted and isinstance(value, str):
            try:
                return validate_tz(value)
            except ValueError:
                continue
    for value in city_data.values():
        if isinstance(value, dict):
            found = extract_timezone(value)
            if found:
                return found
    return None


# --- текущее время и окна ------------------------------------------------------


def local_now(tz_name: str, now_utc: datetime | None = None) -> datetime:
    """Локальное время в поясе tz_name (наивные входные даты считаем UTC)."""
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(ZoneInfo(tz_name))


def local_date(tz_name: str, now_utc: datetime | None = None, offset_days: int = 0) -> date:
    """Календарная дата в поясе пользователя со сдвигом на offset_days суток."""
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return (now + timedelta(days=offset_days)).astimezone(ZoneInfo(tz_name)).date()


def in_morning_window(local_dt: datetime) -> bool:
    return MORNING_WINDOW_START <= local_dt.time() < MORNING_WINDOW_END


def should_send_morning(user: dict, now_utc: datetime | None = None) -> bool:
    """Утреннее расписание: включено, окно 07:00–10:00 и сегодня ещё не отправлено."""
    if not user.get("morning_on"):
        return False
    tz_name = str(user.get("tz") or "")
    if not tz_name:
        return False
    moment = local_now(tz_name, now_utc)
    return in_morning_window(moment) and user.get("last_morning_date") != moment.date().isoformat()


def should_send_report(user: dict, now_utc: datetime | None = None) -> bool:
    """Недельный отчёт: включён, сегодня понедельник, окно и ещё не отправлен."""
    if not user.get("report_on"):
        return False
    tz_name = str(user.get("tz") or "")
    if not tz_name:
        return False
    moment = local_now(tz_name, now_utc)
    return (
        moment.weekday() == 0
        and in_morning_window(moment)
        and user.get("last_report_date") != moment.date().isoformat()
    )


# --- периоды отчётов -------------------------------------------------------------


def last_week_range(today: date) -> tuple[date, date]:
    """Прошлая неделя пн–вс по календарю (для планового отчёта)."""
    this_monday = today - timedelta(days=today.weekday())
    start = this_monday - timedelta(days=7)
    return start, start + timedelta(days=6)


def last_days_range(today: date, days: int = 7) -> tuple[date, date]:
    """Последние `days` дней включая сегодня (для /report)."""
    return today - timedelta(days=days - 1), today


# --- разбор времени ---------------------------------------------------------------


def date_of(value: object) -> date | None:
    """Дата из строки 'YYYY-MM-DD...' (первая часть до времени)."""
    if value in (None, ""):
        return None
    text = str(value).strip()[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def parse_time(value: object, tz_name: str | None = None) -> str | None:
    """Привести время к "HH:mm": "08:30", "8:30", "08:30:00" или ISO-строка.

    Для ISO со смещением время приводится к поясу бота (tz_name); наивная
    строка берётся как есть. Пустое или неразборчивое значение — None.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    match = _HHMM.match(text)
    if match:
        return f"{int(match.group('hours')):02d}:{match.group('minutes')}"
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is not None and tz_name:
        moment = moment.astimezone(ZoneInfo(tz_name))
    return moment.strftime("%H:%M")


_DEADLINE_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%d.%m.%Y %H:%M",
    "%d.%m.%Y",
)


def parse_deadline(value: object) -> tuple[datetime | None, bool]:
    """Срок сдачи ДЗ (overdue_time): (момент, есть ли время в строке).

    Поддерживаются ISO-строки и 'YYYY-MM-DD HH:MM(:SS)', 'DD.MM.YYYY[ HH:MM]'.
    """
    if value in (None, ""):
        return None, False
    text = str(value).strip()
    if not text:
        return None, False
    has_time = bool(re.search(r"\d{1,2}:\d{2}", text))
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return moment.replace(tzinfo=None), has_time
    except ValueError:
        pass
    for fmt in _DEADLINE_FORMATS:
        try:
            return datetime.strptime(text, fmt), has_time
        except ValueError:
            continue
    return None, has_time


# --- нормализация пар -----------------------------------------------------------------


def _first(*values: object) -> object:
    for value in values:
        if value not in (None, ""):
            return value
    return None


def _as_int(value: object) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _clean_text(value: object) -> str | None:
    if value in (None, ""):
        return None
    text = " ".join(str(value).split())
    return text or None


def normalize_lessons(raw_lessons: list, tz_name: str | None = None) -> list[Lesson]:
    """Из «сырых» пар API сделать список Lesson, отсортированный по полю lesson.

    Поля API: lesson, subject_name, started_at, finished_at, teacher_name, room_name.
    Пустые записи пропускаются; сортировка стабильна.
    """
    lessons: list[Lesson] = []
    for index, raw in enumerate(raw_lessons):
        if not isinstance(raw, dict):
            continue
        number = _as_int(_first(raw.get("lesson"), raw.get("lesson_number"), raw.get("number")))
        subject = _clean_text(_first(raw.get("subject_name"), raw.get("subject"), raw.get("name")))
        start = parse_time(
            _first(raw.get("started_at"), raw.get("start"), raw.get("start_time")), tz_name
        )
        end = parse_time(
            _first(raw.get("finished_at"), raw.get("end"), raw.get("end_time")), tz_name
        )
        auditory = _clean_text(
            _first(raw.get("room_name"), raw.get("auditory"), raw.get("room"), raw.get("cabinet"))
        )
        teacher = _clean_text(
            _first(raw.get("teacher_name"), raw.get("teacher"), raw.get("tutor"))
        )
        if subject is None and start is None and number is None:
            continue
        lessons.append(
            Lesson(
                number=number if number is not None else index + 1,
                subject=subject or "Занятие",
                start=start,
                end=end,
                auditory=auditory,
                teacher=teacher,
            )
        )
    lessons.sort(key=lambda lesson: (0, lesson.number) if lesson.number is not None else (1, 0))
    return lessons
