"""Тесты агрегации недельного отчёта на фикстурах (без сети)."""

from datetime import date

from app.formatting import report_parts
from app.report import build_report, build_summary, summarize_homework

START = date(2026, 11, 10)  # вторник прошлой недели
END = date(2026, 11, 16)  # понедельник текущей


def visit(day: str, was: int, subject: str, **marks) -> dict:
    return {"date_visit": day, "status_was": was, "spec_name": subject, **marks}


def make_visits() -> list:
    return [
        visit("2026-11-10T09:00:00", 1, "Алгебра", class_work_mark=5),
        visit("2026-11-11", 0, "Физика"),
        visit("2026-11-12", 1, "Алгебра", class_work_mark=4, home_work_mark="4.5"),
        visit("2026-11-13", 0, "Алгебра"),
        # вне периода — не должен попасть в агрегацию
        visit("2026-11-20", 1, "Химия", class_work_mark=2),
        visit("2026-11-01", 0, "История"),
    ]


PERFORMANCE = {"totalMonth": 4.6, "totalAllTime": "4.4"}
ATTENDANCE = {"statWeek": 95, "statMonth": 92.5, "statTotal": 90, "diffWeek": 3}
HOMEWORK_COUNTS = {"0": 2, "1": 5, "2": 1, "3": 4, "4": 12}


def make_homework_list() -> list:
    return [
        {"name_spec": "Алгебра", "theme": "Квадратные уравнения", "overdue_time": "2026-11-20 23:59"},
        {"name_spec": "Физика", "theme": "Лабораторная №3", "overdue_time": "2026-11-18 12:00"},
        {"name_spec": "История", "theme": "Реферат", "overdue_time": None},
        {"name_spec": "Химия", "theme": "Задачник", "overdue_time": "2026-11-19"},
        {"name_spec": "Литература", "theme": "Сочинение", "overdue_time": "18.11.2026 09:00"},
        {"name_spec": "Английский", "theme": "Эссе", "overdue_time": "2026-11-17 10:00"},
    ]


def test_aggregation_full():
    report = build_report(
        make_visits(), PERFORMANCE, ATTENDANCE, HOMEWORK_COUNTS, make_homework_list(), START, END
    )
    assert report.visited == 2
    assert report.missed == 2
    assert report.missed_by_subject == {"Физика": 1, "Алгебра": 1}
    assert len(report.marks) == 3
    assert report.marks_average == 4.5
    assert report.best_mark is not None and report.best_mark.value == 5.0
    assert report.worst_mark is not None and report.worst_mark.value == 4.0
    assert report.avg_month == 4.6
    assert report.avg_all_time == 4.4
    assert report.attendance["stat_week"] == 95.0
    assert report.homework_overdue == 2
    assert report.homework_checked == 5
    assert report.homework_on_check == 1
    assert report.homework_current == 4
    assert report.summary == "Есть пропуски и просроченные ДЗ"


def test_deadlines_sorted_and_capped():
    report = build_report(
        make_visits(), PERFORMANCE, ATTENDANCE, HOMEWORK_COUNTS, make_homework_list(), START, END
    )
    assert len(report.deadlines) == 5
    # порядок по ближайшему сроку: 17-е, 18-е 09:00, 18-е 12:00, 19-е, 20-е
    subjects = [deadline.subject for deadline in report.deadlines]
    assert subjects == ["Английский", "Литература", "Физика", "Химия", "Алгебра"]
    # «без срока» в топ-5 не попадает — идёт последним и отбрасывается
    _, _, _, _, deadlines = summarize_homework(HOMEWORK_COUNTS, make_homework_list())
    assert deadlines[-1].subject != "История"
    small = summarize_homework({}, [{"name_spec": "История", "theme": "Реферат", "overdue_time": None},
                                    {"name_spec": "Алгебра", "theme": "ДЗ", "overdue_time": "2026-11-20"}])[4]
    assert [deadline.subject for deadline in small] == ["Алгебра", "История"]


def test_report_text():
    report = build_report(
        make_visits(), PERFORMANCE, ATTENDANCE, HOMEWORK_COUNTS, make_homework_list(), START, END
    )
    text = report_parts(report)[0]
    assert "📊 Отчёт за период: 10 – 16 ноября" in text
    assert "📚 Занятия: посещено 2, пропущено 2" in text
    assert "  — Алгебра: 1" in text
    assert "  — Физика: 1" in text
    assert "📝 Оценки за период: 3" in text
    assert "  — 5 — Алгебра, 10 ноября" in text
    assert "  Средняя за период: 4.5" in text
    assert "лучшая 5 (Алгебра, 10 ноября)" in text
    assert "худшая 4 (Алгебра, 12 ноября)" in text
    assert "📈 Средний балл: за месяц 4.6, за всё время 4.4" in text
    assert "✅ Посещаемость: неделя 95, месяц 92.5, всего 90, динамика недели +3" in text
    assert "📂 ДЗ: просрочено 2, на проверке 1, текущих 4" in text
    assert "  — Английский — Эссе — до 17 ноября, 10:00" in text
    assert "  — Химия — Задачник — до 19 ноября" in text  # без времени в строке срока
    assert "срок не указан" not in text  # ДЗ без срока отсеивается при заполненном топ-5
    assert "Итог: Есть пропуски и просроченные ДЗ" in text


def test_empty_period():
    report = build_report([], {}, {}, {}, [], START, END)
    assert report.visited == 0 and report.missed == 0
    assert report.marks == []
    assert report.marks_average is None
    assert report.avg_month is None and report.avg_all_time is None
    assert report.homework_overdue is None
    assert report.summary == "Всё хорошо"
    text = report_parts(report)[0]
    assert "📚 Занятия: посещено 0, пропущено 0" in text
    assert "📝" not in text  # блок оценок пропускается
    assert "📈" not in text
    assert "✅" not in text
    assert "Итог: Всё хорошо" in text


def test_homework_counters_from_list_form():
    overdue, checked, on_check, current, _ = summarize_homework(
        [{"type": 0, "count": 3}, {"type": 3, "count": 7}], []
    )
    assert (overdue, checked, on_check, current) == (3, None, None, 7)


def test_build_summary_combinations():
    assert build_summary(0, None) == "Всё хорошо"
    assert build_summary(0, 0) == "Всё хорошо"
    assert build_summary(2, None) == "Есть пропуски"
    assert build_summary(0, 3) == "Есть просроченные ДЗ"
    assert build_summary(2, 3) == "Есть пропуски и просроченные ДЗ"
