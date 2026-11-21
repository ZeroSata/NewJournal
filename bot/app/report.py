"""Недельный отчёт: агрегация данных API в чистых функциях (без сети и aiogram).

На вход — «сырые» ответы журнала и период, на выход — ReportData, которую
formatting.py превращает в сообщение. Всё защитно: пропущенные/пустые поля
превращаются в None/0 и блоки просто не показываются.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from .schedule import date_of, parse_deadline

# Поля с оценками в записи посещения (student-visits).
MARK_FIELDS = (
    "control_work_mark",
    "home_work_mark",
    "lab_work_mark",
    "class_work_mark",
    "practical_work_mark",
    "final_work_mark",
)

# Типы счётчиков ДЗ из /count/homework.
HOMEWORK_OVERDUE = 0  # просрочено
HOMEWORK_CHECKED = 1  # проверено
HOMEWORK_ON_CHECK = 2  # на проверке
HOMEWORK_CURRENT = 3  # текущие
HOMEWORK_TOTAL = 4  # всего


@dataclass(frozen=True)
class MarkEntry:
    subject: str
    day: date
    value: float


@dataclass(frozen=True)
class Deadline:
    """Ближайший срок сдачи текущего ДЗ."""

    subject: str
    theme: str
    moment: datetime | None
    has_time: bool


@dataclass(frozen=True)
class ReportData:
    period_start: date
    period_end: date
    visited: int
    missed: int
    missed_by_subject: dict[str, int]
    marks: list[MarkEntry]
    marks_average: float | None
    best_mark: MarkEntry | None
    worst_mark: MarkEntry | None
    avg_month: float | None
    avg_all_time: float | None
    attendance: dict[str, float | None]
    homework_overdue: int | None
    homework_checked: int | None
    homework_on_check: int | None
    homework_current: int | None
    deadlines: list[Deadline]
    summary: str


def _parse_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _int_or_none(value: float | None) -> int | None:
    return int(value) if value is not None else None


def _in_period(value: object, start: date, end: date) -> bool:
    day = date_of(value)
    return day is not None and start <= day <= end


def _subject_of(item: dict) -> str:
    return str(item.get("spec_name") or item.get("subject_name") or "Без предмета")


# --- блоки агрегации ---------------------------------------------------------------


def summarize_visits(visits: list, start: date, end: date) -> tuple[int, int, dict[str, int]]:
    """Посещено/пропущено за период (status_was: 1 был, 0 не был) + пропуски по предметам."""
    visited = missed = 0
    by_subject: dict[str, int] = {}
    for item in visits:
        if not isinstance(item, dict) or not _in_period(item.get("date_visit"), start, end):
            continue
        subject = _subject_of(item)
        was = item.get("status_was")
        if was == 1 or was == "1":
            visited += 1
        elif was == 0 or was == "0":
            missed += 1
            by_subject[subject] = by_subject.get(subject, 0) + 1
    return visited, missed, by_subject


def summarize_marks(
    visits: list, start: date, end: date
) -> tuple[list[MarkEntry], float | None, MarkEntry | None, MarkEntry | None]:
    """Все непустые *_mark за период + средняя, лучшая и худшая оценки."""
    entries: list[MarkEntry] = []
    for item in visits:
        if not isinstance(item, dict) or not _in_period(item.get("date_visit"), start, end):
            continue
        subject = _subject_of(item)
        day = date_of(item.get("date_visit"))
        if day is None:
            continue
        for field_name in MARK_FIELDS:
            value = _parse_float(item.get(field_name))
            if value is not None:
                entries.append(MarkEntry(subject=subject, day=day, value=value))
    if not entries:
        return [], None, None, None
    average = round(sum(entry.value for entry in entries) / len(entries), 2)
    best = max(entries, key=lambda entry: entry.value)
    worst = min(entries, key=lambda entry: entry.value)
    return entries, average, best, worst


def summarize_performance(performance: object) -> tuple[float | None, float | None]:
    """totalMonth и totalAllTime из academic-performance."""
    if not isinstance(performance, dict):
        return None, None
    return _parse_float(performance.get("totalMonth")), _parse_float(
        performance.get("totalAllTime")
    )


def summarize_attendance(attendance: object) -> dict[str, float | None]:
    """statWeek/statMonth/statTotal/diffWeek из attendance-statistic (защитно)."""
    result: dict[str, float | None] = {
        "stat_week": None,
        "stat_month": None,
        "stat_total": None,
        "diff_week": None,
    }
    if isinstance(attendance, dict):
        pairs = (
            ("stat_week", "statWeek"),
            ("stat_month", "statMonth"),
            ("stat_total", "statTotal"),
            ("diff_week", "diffWeek"),
        )
        for our_key, api_key in pairs:
            value = _parse_float(attendance.get(api_key))
            if value is None:
                value = _parse_float(attendance.get(our_key))
            result[our_key] = value
    return result


def summarize_homework(
    counts: object, homework_list: list
) -> tuple[int | None, int | None, int | None, int | None, list[Deadline]]:
    """Счётчики ДЗ (формат защитный: словарь или список {'type': N, 'count': M})
    и до 5 ближайших сроков сдачи из списка текущих ДЗ."""
    counter_map: dict[int, float] = {}
    if isinstance(counts, dict):
        for key, value in counts.items():
            try:
                counter_map[int(key)] = _parse_float(value) or 0.0
            except (TypeError, ValueError):
                continue
    elif isinstance(counts, list):
        for item in counts:
            if isinstance(item, dict) and "type" in item:
                try:
                    counter_map[int(item["type"])] = _parse_float(item.get("count")) or 0.0
                except (TypeError, ValueError):
                    continue

    def counter(type_code: int) -> int | None:
        return _int_or_none(counter_map[type_code]) if type_code in counter_map else None

    deadlines: list[Deadline] = []
    for item in homework_list:
        if not isinstance(item, dict):
            continue
        subject = str(item.get("name_spec") or "Без предмета")
        theme = str(item.get("theme") or "Без темы")
        moment, has_time = parse_deadline(item.get("overdue_time"))
        deadlines.append(Deadline(subject=subject, theme=theme, moment=moment, has_time=has_time))
    deadlines.sort(key=lambda d: (d.moment is None, d.moment or datetime.max))
    return (
        counter(HOMEWORK_OVERDUE),
        counter(HOMEWORK_CHECKED),
        counter(HOMEWORK_ON_CHECK),
        counter(HOMEWORK_CURRENT),
        deadlines[:5],
    )


def build_summary(missed: int, overdue: int | None) -> str:
    """Одна строка вывода, без выдуманных советов."""
    has_missed = missed > 0
    has_overdue = bool(overdue)
    if has_missed and has_overdue:
        return "Есть пропуски и просроченные ДЗ"
    if has_missed:
        return "Есть пропуски"
    if has_overdue:
        return "Есть просроченные ДЗ"
    return "Всё хорошо"


def build_report(
    visits: list,
    performance: object,
    attendance: object,
    homework_counts: object,
    homework_list: list,
    period_start: date,
    period_end: date,
) -> ReportData:
    """Собрать ReportData из «сырых» данных API за период."""
    visited, missed, missed_by_subject = summarize_visits(visits, period_start, period_end)
    marks, average, best, worst = summarize_marks(visits, period_start, period_end)
    avg_month, avg_all_time = summarize_performance(performance)
    attendance_summary = summarize_attendance(attendance)
    overdue, checked, on_check, current, deadlines = summarize_homework(
        homework_counts, homework_list
    )
    summary = build_summary(missed, overdue)
    return ReportData(
        period_start=period_start,
        period_end=period_end,
        visited=visited,
        missed=missed,
        missed_by_subject=missed_by_subject,
        marks=marks,
        marks_average=average,
        best_mark=best,
        worst_mark=worst,
        avg_month=avg_month,
        avg_all_time=avg_all_time,
        attendance=attendance_summary,
        homework_overdue=overdue,
        homework_checked=checked,
        homework_on_check=on_check,
        homework_current=current,
        deadlines=deadlines,
        summary=summary,
    )
