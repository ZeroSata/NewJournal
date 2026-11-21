"""Хэндлеры команд (/start, /today, /tomorrow), фильтр владельца и обработка ошибок."""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.dispatcher.middlewares.base import BaseMiddleware
from aiogram.filters import Command, CommandStart
from aiogram.types import Message
from aiogram.types.error_event import ErrorEvent

from .config import Settings
from .formatting import day_message
from .journal_client import JournalAPIError, JournalClient
from .schedule import date_in_tz, normalize_lessons

log = logging.getLogger(__name__)

router = Router(name="commands")

PRIVATE_MESSAGE = "Бот приватный"


class OwnerOnlyMiddleware(BaseMiddleware):
    """Пропускает к хэндлерам только владельца (по chat id).

    Чужим на /start показывается их chat id (чтобы владелец мог узнать
    и вписать свой id в OWNER_ID), на остальные команды — короткий отказ.
    Если OWNER_ID ещё не задан, /start тоже отвечает chat id — иначе
    владельцу некому его показать.
    """

    def __init__(self, owner_id: int | None) -> None:
        self._owner_id = owner_id

    async def __call__(self, handler, event: Message, data: dict):
        chat_id = event.chat.id
        if self._owner_id is not None and chat_id == self._owner_id:
            return await handler(event, data)
        if (event.text or "").startswith("/start"):
            hint = ""
            if self._owner_id is None:
                hint = "\nВпишите это число в OWNER_ID в файле .env и перезапустите бота."
            await event.answer(
                f"{PRIVATE_MESSAGE}.\nВаш chat id: <code>{chat_id}</code>{hint}"
            )
            return
        await event.answer(PRIVATE_MESSAGE)
        return


@router.message(CommandStart())
async def cmd_start(message: Message, settings: Settings) -> None:
    await message.answer(
        "Привет! Я показываю расписание пар из журнала.\n"
        "/today — пары на сегодня,\n"
        "/tomorrow — пары на завтра."
    )


@router.message(Command("today"))
async def cmd_today(message: Message, settings: Settings, journal: JournalClient) -> None:
    await _send_day(message, settings, journal, offset_days=0)


@router.message(Command("tomorrow"))
async def cmd_tomorrow(message: Message, settings: Settings, journal: JournalClient) -> None:
    await _send_day(message, settings, journal, offset_days=1)


async def _send_day(
    message: Message, settings: Settings, journal: JournalClient, *, offset_days: int
) -> None:
    label = "Сегодня" if offset_days == 0 else "Завтра"
    try:
        day = date_in_tz(settings.bot_tz, offset_days=offset_days)
        raw_lessons = await journal.get_lessons(day)
    except JournalAPIError as exc:
        # Пользователю — короткая фраза, трейсбек остаётся только в логе.
        log.exception("Не удалось получить расписание: %s", exc)
        await message.answer(f"Не удалось получить расписание: {exc}")
        return
    lessons = normalize_lessons(raw_lessons, settings.bot_tz)
    for part in day_message(label, day, lessons):
        await message.answer(part)


async def on_error(event: ErrorEvent) -> bool:
    """Глобальный обработчик: одна ошибка не должна ронять бота."""
    log.error("Необработанная ошибка при обработке апдейта", exc_info=event.exception)
    message = event.update.message
    if message is not None:
        try:
            await message.answer("Что-то сломалось, попробуйте ещё раз позже.")
        except Exception:  # noqa: BLE001 — даже ответ об ошибке не должен ронять бота
            log.exception("Не удалось отправить сообщение об ошибке")
    return True
