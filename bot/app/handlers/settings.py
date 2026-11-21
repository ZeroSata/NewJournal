"""Настройки рассылок: /settings с inline-кнопками вкл/выкл.

Время рассылок фиксировано (07:00 по поясу пользователя) и из чата
не меняется — переключаются только сами рассылки.
"""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from ..db import Database
from ..messages import (
    BTN_CLOSE,
    BTN_MORNING_OFF,
    BTN_MORNING_ON,
    BTN_REPORT_OFF,
    BTN_REPORT_ON,
    NOT_CONNECTED,
    SETTINGS_HEADER,
    SETTINGS_SAVED,
    SETTINGS_UPDATED,
)

log = logging.getLogger(__name__)
router = Router(name="settings")


def _state_text(user: dict) -> str:
    return SETTINGS_HEADER.format(
        morning="вкл" if user["morning_on"] else "выкл",
        report="вкл" if user["report_on"] else "выкл",
    )


def _keyboard(user: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=BTN_MORNING_ON if user["morning_on"] else BTN_MORNING_OFF,
                    callback_data="settings:morning",
                )
            ],
            [
                InlineKeyboardButton(
                    text=BTN_REPORT_ON if user["report_on"] else BTN_REPORT_OFF,
                    callback_data="settings:report",
                )
            ],
            [InlineKeyboardButton(text=BTN_CLOSE, callback_data="settings:close")],
        ]
    )


@router.message(Command("settings"))
async def cmd_settings(message: Message, db: Database) -> None:
    user = await db.get_user(message.chat.id)
    if user is None:
        await message.answer(NOT_CONNECTED)
        return
    await message.answer(_state_text(user), reply_markup=_keyboard(user))


@router.callback_query(F.data.startswith("settings:"))
async def on_setting_toggle(callback: CallbackQuery, db: Database) -> None:
    if callback.message is None:
        await callback.answer()
        return
    tg_id = callback.message.chat.id
    action = (callback.data or "").split(":", 1)[-1]
    user = await db.get_user(tg_id)
    if user is None:
        await callback.answer(NOT_CONNECTED, show_alert=True)
        return
    if action == "morning":
        await db.set_morning_on(tg_id, not user["morning_on"])
    elif action == "report":
        await db.set_report_on(tg_id, not user["report_on"])
    elif action == "close":
        try:
            await callback.message.delete()
        except Exception:  # noqa: BLE001
            pass
        await callback.answer(SETTINGS_UPDATED)
        return
    else:
        await callback.answer()
        return
    user = await db.get_user(tg_id)
    if user is not None:
        try:
            await callback.message.edit_text(_state_text(user), reply_markup=_keyboard(user))
        except Exception:  # noqa: BLE001 — сообщение могло не измениться
            pass
    await callback.answer(SETTINGS_SAVED)
