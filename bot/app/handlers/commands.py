"""Команды: /today /tomorrow /report /tz /logout /privacy /help /stats.

Все ошибки журнала показываются короткой фразой без трейсбека
(трейсбек остаётся только в логе). Токены пользователя не логируются.
"""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from ..config import Config
from ..crypto import CryptoError, SecretVault
from ..db import Database
from ..formatting import report_parts, schedule_parts
from ..journal_client import JournalClient, JournalError, SessionExpired, UserSession
from ..messages import (
    ADMIN_ONLY,
    HELP_TEXT,
    LOGOUT_DONE,
    LOGOUT_NOTHING,
    NOT_CONNECTED,
    PRIVACY_TEXT,
    REPORT_FAILED,
    SCHEDULE_FAILED,
    SESSION_EXPIRED,
    STATS_NO_DISPATCH,
    STATS_TEXT,
    TZ_CURRENT,
    TZ_INVALID,
    TZ_SET,
)
from ..report import build_report
from ..schedule import (
    last_days_range,
    local_date,
    local_now,
    normalize_lessons,
    validate_tz,
)
from ..scheduler import DispatchScheduler

log = logging.getLogger(__name__)
router = Router(name="commands")


def _load_session(vault: SecretVault, user: dict) -> UserSession:
    return UserSession(vault.decrypt(user["secret_blob"]))


async def _persist_session(db: Database, vault: SecretVault, tg_id: int, session: UserSession) -> None:
    """После refresh/перелогина в сессии свежие токены — сохраняем их в базу."""
    if session.changed:
        await db.update_secret(tg_id, vault.encrypt(session.to_dict()))


# --- расписание ----------------------------------------------------------------


@router.message(Command("today"))
async def cmd_today(
    message: Message, db: Database, vault: SecretVault, client: JournalClient
) -> None:
    await _send_day(message, db, vault, client, offset_days=0)


@router.message(Command("tomorrow"))
async def cmd_tomorrow(
    message: Message, db: Database, vault: SecretVault, client: JournalClient
) -> None:
    await _send_day(message, db, vault, client, offset_days=1)


async def _send_day(
    message: Message,
    db: Database,
    vault: SecretVault,
    client: JournalClient,
    *,
    offset_days: int,
) -> None:
    user = await db.get_user(message.chat.id)
    if user is None:
        await message.answer(NOT_CONNECTED)
        return
    tz_name = str(user["tz"])
    day = local_date(tz_name, offset_days=offset_days)
    label = "на сегодня" if offset_days == 0 else "на завтра"
    try:
        session = _load_session(vault, user)
        raw_lessons = await client.get_schedule_for_date(session, message.chat.id, day)
    except (CryptoError, SessionExpired):
        log.info("Расписание %s: нужна повторная авторизация (%s)", label, message.chat.id)
        await message.answer(SESSION_EXPIRED)
        return
    except JournalError as exc:
        log.exception("Расписание %s: ошибка журнала", label)
        await message.answer(SCHEDULE_FAILED.format(reason=exc))
        return
    lessons = normalize_lessons(raw_lessons, tz_name)
    for part in schedule_parts(label, day, lessons):
        await message.answer(part)
    await _persist_session(db, vault, message.chat.id, session)


# --- отчёт ------------------------------------------------------------------------


@router.message(Command("report"))
async def cmd_report(
    message: Message, db: Database, vault: SecretVault, client: JournalClient
) -> None:
    user = await db.get_user(message.chat.id)
    if user is None:
        await message.answer(NOT_CONNECTED)
        return
    tz_name = str(user["tz"])
    start, end = last_days_range(local_date(tz_name), days=7)
    try:
        session = _load_session(vault, user)
        inputs = await client.get_report_inputs(session, message.chat.id)
    except (CryptoError, SessionExpired):
        log.info("Отчёт: нужна повторная авторизация (%s)", message.chat.id)
        await message.answer(SESSION_EXPIRED)
        return
    except JournalError as exc:
        log.exception("Отчёт: ошибка журнала")
        await message.answer(REPORT_FAILED.format(reason=exc))
        return
    report = build_report(
        inputs["visits"],
        inputs["performance"],
        inputs["attendance"],
        inputs["homework_counts"],
        inputs["homework_list"],
        start,
        end,
    )
    for part in report_parts(report):
        await message.answer(part)
    await _persist_session(db, vault, message.chat.id, session)


# --- прочие команды ----------------------------------------------------------------


@router.message(Command("tz"))
async def cmd_tz(message: Message, command: CommandObject, db: Database) -> None:
    user = await db.get_user(message.chat.id)
    if user is None:
        await message.answer(NOT_CONNECTED)
        return
    argument = (command.args or "").strip()
    if not argument:
        await message.answer(
            TZ_CURRENT.format(
                tz=user["tz"], local_time=local_now(str(user["tz"])).strftime("%H:%M")
            )
        )
        return
    try:
        tz_name = validate_tz(argument)
    except ValueError:
        await message.answer(TZ_INVALID)
        return
    await db.set_tz(message.chat.id, tz_name)
    await message.answer(TZ_SET.format(tz=tz_name, local_time=local_now(tz_name).strftime("%H:%M")))


@router.message(Command("logout"))
async def cmd_logout(message: Message, db: Database) -> None:
    deleted = await db.delete_user(message.chat.id)
    await message.answer(LOGOUT_DONE if deleted else LOGOUT_NOTHING)


@router.message(Command("privacy"))
async def cmd_privacy(message: Message) -> None:
    await message.answer(PRIVACY_TEXT)


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(HELP_TEXT)


@router.message(Command("stats"))
async def cmd_stats(
    message: Message, config: Config, db: Database, dispatch: DispatchScheduler
) -> None:
    if config.admin_id is None or message.chat.id != config.admin_id:
        await message.answer(ADMIN_ONLY)
        return
    users = await db.count_users()
    summary = dispatch.last_summary
    if not summary:
        await message.answer(STATS_NO_DISPATCH.format(users=users))
        return
    await message.answer(
        STATS_TEXT.format(
            users=users,
            date=summary.get("date"),
            sent=summary.get("sent", 0),
            failed=summary.get("failed", 0),
            pending=summary.get("pending", 0),
        )
    )
