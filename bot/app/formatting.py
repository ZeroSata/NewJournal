"""HTML-сообщения: расписание и недельный отчёт.

Весь внешний текст (предметы, аудитории, преподаватели, темы ДЗ) проходит
html.escape. Сообщение длиннее 4096 символов разбивается на части
по границам пар / секций отчёта.
"""

from __future__ import annotations

import html
from datetime import date, datetime

from .report import Deadline, MarkEntry, ReportData
from .schedule import Lesson

MESSAGE_LIMIT = 4096  # лимит Telegram для текстового сообщения

# Дни недели и месяцы — собственные словари, чтобы не зависеть от локали системы.
WEEKDAYS_RU = (
    "понедельник",
    "вторник",
    "среда",
    "четверг",
    "пятница",
    "суббота",
    "воскресенье",
)
MONTHS_GENITIVE_RU = {
    1: "января",
    2: "февраля",
    3: "марта",
    4: "апреля",
    5: "мая",
    6: "июня",
    7: "июля",
    8: "августа",
    9: "сентября",
    10: "октября",
    11: "ноября",
    12: "декабря",
}

# Номера пар 1–9 — эмодзи, дальше — обычное число.
NUMBER_EMOJI = {1: "1️⃣", 2: "2️⃣", 3: "3️⃣", 4: "4️⃣", 5: "5️⃣", 6: "6️⃣", 7: "7️⃣", 8: "8️⃣", 9: "9️⃣"}

NO_LESSONS_TEXT = {"на сегодня": "Сегодня пар нет 🎉", "на завтра": "Завтра пар нет 🎉"}


def _esc(value: object) -> str:
    return html.escape(str(value), quote=False)


def number_label(number: int | None) -> str:
    if number is not None and number in NUMBER_EMOJI:
        return NUMBER_EMOJI[number]
    if number is None:
        return "•"
    return f"{number}."


def ru_day_month(day: date) -> str:
    return f"{day.day} {MONTHS_GENITIVE_RU[day.month]}"


def day_title(day: date) -> str:
    return f"{WEEKDAYS_RU[day.weekday()]}, {ru_day_month(day)}"


def _fmt_mark(value: float | None) -> str:
    if value is None:
        return "—"
    if float(value).is_integer():
        return str(int(value))
    return f"{round(value, 2):g}"


def _fmt_num(value: float | None) -> str:
    if value is None:
        return "—"
    if float(value).is_integer():
        return str(int(value))
    return f"{round(value, 2):g}"


def _split_blocks(lead: str, blocks: list[str], limit: int) -> list[str]:
    """Первая часть = lead + первые блоки; разрывы только по границам блоков."""
    parts: list[str] = []
    current = lead
    for block in blocks:
        candidate = f"{current}\n\n{block}" if current else block
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            parts.append(current)
        if len(block) > limit:  # один блок больше лимита — крайне маловероятно
            block = block[: limit - 1] + "…"
        current = block
    if current:
        parts.append(current)
    return parts


# --- расписание --------------------------------------------------------------


def lesson_block(lesson: Lesson) -> str:
    """1️⃣ 08:30–10:00 · Математика
        🚪 ауд. 304 · 👤 Иванов И. И.

    Отсутствующие поля (время, аудитория, преподаватель) пропускаются.
    """
    time_part = ""
    if lesson.start and lesson.end:
        time_part = f"{lesson.start}–{lesson.end} · "
    elif lesson.start:
        time_part = f"{lesson.start} · "
    first_line = f"{number_label(lesson.number)} {time_part}{_esc(lesson.subject)}"
    extra: list[str] = []
    if lesson.auditory:
        extra.append(f"🚪 ауд. {_esc(lesson.auditory)}")
    if lesson.teacher:
        extra.append(f"👤 {_esc(lesson.teacher)}")
    if extra:
        first_line += "\n    " + " · ".join(extra)
    return first_line


def schedule_parts(
    label: str, day: date, lessons: list[Lesson], limit: int = MESSAGE_LIMIT
) -> list[str]:
    """Сообщение «📅 Расписание на сегодня — вторник, 17 ноября …» частями ≤ limit."""
    if not lessons:
        return [NO_LESSONS_TEXT.get(label, f"{label} пар нет 🎉")]
    header = f"📅 Расписание {label} — {day_title(day)}"
    summary_bits = [f"Пар: {len(lessons)}"]
    first_start = next((lesson.start for lesson in lessons if lesson.start), None)
    last_end = next((lesson.end for lesson in reversed(lessons) if lesson.end), None)
    if first_start and last_end:
        summary_bits.append(f"первая в {first_start}, последняя заканчивается в {last_end}")
    elif first_start:
        summary_bits.append(f"первая в {first_start}")
    lead = f"{header}\n{' · '.join(summary_bits)}"
    return _split_blocks(lead, [lesson_block(lesson) for lesson in lessons], limit)


# --- недельный отчёт ------------------------------------------------------------


def _period_text(start: date, end: date) -> str:
    if start == end:
        return ru_day_month(start)
    if start.year != end.year:
        return f"{ru_day_month(start)} {start.year} – {ru_day_month(end)} {end.year}"
    if start.month == end.month:
        return f"{start.day} – {end.day} {MONTHS_GENITIVE_RU[end.month]}"
    return f"{ru_day_month(start)} – {ru_day_month(end)}"


def _deadline_text(deadline: Deadline) -> str:
    if deadline.moment is None:
        return "срок не указан"
    base = f"до {ru_day_month(deadline.moment.date())}"
    if deadline.has_time:
        base += f", {deadline.moment.strftime('%H:%M')}"
    return base


def _mark_line(entry: MarkEntry) -> str:
    return f"  — {_fmt_mark(entry.value)} — {_esc(entry.subject)}, {ru_day_month(entry.day)}"


def report_parts(report: ReportData, limit: int = MESSAGE_LIMIT) -> list[str]:
    """Недельный отчёт частями ≤ limit; блоки без данных пропускаются."""
    header = f"📊 Отчёт за период: {_period_text(report.period_start, report.period_end)}"
    body: list[str] = []

    visits_line = f"📚 Занятия: посещено {report.visited}, пропущено {report.missed}"
    if report.missed_by_subject:
        lines = [
            f"  — {_esc(subject)}: {count}"
            for subject, count in sorted(
                report.missed_by_subject.items(), key=lambda item: (-item[1], item[0])
            )
        ]
        body.append("\n".join([visits_line, *lines]))
    else:
        body.append(visits_line)

    if report.marks:
        stats = [f"Средняя за период: {_fmt_mark(report.marks_average)}"]
        if report.best_mark is not None:
            stats.append(
                f"лучшая {_fmt_mark(report.best_mark.value)} "
                f"({_esc(report.best_mark.subject)}, {ru_day_month(report.best_mark.day)})"
            )
        if report.worst_mark is not None:
            stats.append(
                f"худшая {_fmt_mark(report.worst_mark.value)} "
                f"({_esc(report.worst_mark.subject)}, {ru_day_month(report.worst_mark.day)})"
            )
        lines = [_mark_line(entry) for entry in report.marks]
        body.append("\n".join([f"📝 Оценки за период: {len(report.marks)}", *lines, "  " + " · ".join(stats)]))

    if report.avg_month is not None or report.avg_all_time is not None:
        bits: list[str] = []
        if report.avg_month is not None:
            bits.append(f"за месяц {_fmt_mark(report.avg_month)}")
        if report.avg_all_time is not None:
            bits.append(f"за всё время {_fmt_mark(report.avg_all_time)}")
        body.append("📈 Средний балл: " + ", ".join(bits))

    attendance = report.attendance
    if any(value is not None for value in attendance.values()):
        bits = []
        if attendance.get("stat_week") is not None:
            bits.append(f"неделя {_fmt_num(attendance['stat_week'])}")
        if attendance.get("stat_month") is not None:
            bits.append(f"месяц {_fmt_num(attendance['stat_month'])}")
        if attendance.get("stat_total") is not None:
            bits.append(f"всего {_fmt_num(attendance['stat_total'])}")
        diff = attendance.get("diff_week")
        if diff is not None:
            bits.append(f"динамика недели {diff:+g}")
        body.append("✅ Посещаемость: " + ", ".join(bits))

    homework_bits: list[str] = []
    if report.homework_overdue is not None:
        homework_bits.append(f"просрочено {report.homework_overdue}")
    if report.homework_on_check is not None:
        homework_bits.append(f"на проверке {report.homework_on_check}")
    if report.homework_current is not None:
        homework_bits.append(f"текущих {report.homework_current}")
    if homework_bits or report.deadlines:
        lines = ["📂 ДЗ: " + ", ".join(homework_bits) if homework_bits else "📂 ДЗ"]
        for deadline in report.deadlines:
            lines.append(
                f"  — {_esc(deadline.subject)} — {_esc(deadline.theme)} — {_deadline_text(deadline)}"
            )
        body.append("\n".join(lines))

    body.append(f"Итог: {_esc(report.summary)}")
    return _split_blocks(header, body, limit)
