"""Онбординг: предупреждение → согласие → логин → пароль (FSM).

Безопасность:
- сообщения с логином и паролем сразу удаляются из чата (message.delete());
- пароль не попадает в логи, исключения и FSM-данные;
- не более 3 неудачных попыток подряд → кулдаун 10 минут;
- не более 5 попыток входа в час на пользователя (в памяти процесса).
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict, deque

from aiogram import F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from ..config import Config
from ..crypto import SecretVault
from ..db import Database
from ..journal_client import AuthError, JournalClient, JournalError, UserSession
from ..messages import (
    ALREADY_CONNECTED,
    ASK_LOGIN,
    ASK_PASSWORD,
    CONSENT_BUTTON,
    CONSENT_WARNING,
    LOGIN_COOLDOWN,
    LOGIN_FAILED_LEFT,
    LOGIN_HOURLY_LIMIT,
    LOGIN_SUCCESS,
)
from ..schedule import extract_timezone, local_now, validate_tz

log = logging.getLogger(__name__)
router = Router(name="onboarding")


class Onboarding(StatesGroup):
    waiting_login = State()
    waiting_password = State()


# Команды, которые во время онбординга работают как обычно (текст с ними не
# считается логином/паролем и не съедается FSM-состоянием).
KNOWN_COMMANDS = {
    "/start",
    "/login",
    "/help",
    "/today",
    "/tomorrow",
    "/report",
    "/settings",
    "/tz",
    "/logout",
    "/privacy",
    "/stats",
}


class LoginLimits:
    """Лимиты попыток входа — только в памяти процесса, без секретов."""

    def __init__(
        self,
        hourly: int = 5,
        max_consecutive: int = 3,
        cooldown_sec: int = 600,
    ) -> None:
        self.hourly = hourly
        self.max_consecutive = max_consecutive
        self.cooldown_sec = cooldown_sec
        self._attempts: dict[int, deque[float]] = defaultdict(deque)
        self._fails: dict[int, int] = defaultdict(int)
        self._cooldown_until: dict[int, float] = {}

    def denial_reason(self, tg_id: int) -> str | None:
        """None — попытка разрешена; иначе текст отказа."""
        now = time.monotonic()
        if self._cooldown_until.get(tg_id, 0.0) > now:
            return LOGIN_COOLDOWN
        window = self._attempts[tg_id]
        while window and now - window[0] > 3600:
            window.popleft()
        if len(window) >= self.hourly:
            return LOGIN_HOURLY_LIMIT
        return None

    def register_attempt(self, tg_id: int) -> None:
        self._attempts[tg_id].append(time.monotonic())

    def register_success(self, tg_id: int) -> None:
        self._fails.pop(tg_id, None)
        self._cooldown_until.pop(tg_id, None)

    def register_failure(self, tg_id: int) -> str | None:
        """Увеличить счётчик неудач; вернуть текст кулдауна, если он включился."""
        self._fails[tg_id] += 1
        if self._fails[tg_id] >= self.max_consecutive:
            self._cooldown_until[tg_id] = time.monotonic() + self.cooldown_sec
            self._fails[tg_id] = 0
            return LOGIN_COOLDOWN
        return None

    def failures_left(self, tg_id: int) -> int:
        return self.max_consecutive - self._fails[tg_id]


async def _delete_message(message: Message) -> None:
    """Удалить сообщение с секретом; в редких случаях это может не удаться."""
    try:
        await message.delete()
    except Exception:  # noqa: BLE001 — удаление не критично для работы
        log.info("Не удалось удалить сообщение с учётными данными из чата")


def _looks_like_command(text: str) -> bool:
    first = text.split(maxsplit=1)[0] if text.strip() else ""
    return first in KNOWN_COMMANDS


# --- онбординг ------------------------------------------------------------------


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, db: Database) -> None:
    tg_id = message.chat.id
    if await db.get_user(tg_id) is not None:
        await state.clear()
        await message.answer(ALREADY_CONNECTED)
        return
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=CONSENT_BUTTON, callback_data="onboarding:consent")]]
    )
    await message.answer(CONSENT_WARNING, reply_markup=keyboard)


@router.callback_query(F.data == "onboarding:consent")
async def on_consent(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Onboarding.waiting_login)
    if callback.message is not None:
        await callback.message.answer(ASK_LOGIN)
    await callback.answer()


@router.message(Command("login"))
async def cmd_login(message: Message, state: FSMContext) -> None:
    """Повторный вход без показа предупреждения (например, после истечения сессии)."""
    await state.set_state(Onboarding.waiting_login)
    await message.answer(ASK_LOGIN)


@router.message(Onboarding.waiting_login, F.text)
async def on_login(message: Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    await _delete_message(message)  # логин удаляем немедленно
    if _looks_like_command(text):
        raise SkipHandler  # команды во время онбординга работают как обычно
    await state.update_data(username=text)
    await state.set_state(Onboarding.waiting_password)
    await message.answer(ASK_PASSWORD)


@router.message(Onboarding.waiting_password, F.text)
async def on_password(
    message: Message,
    state: FSMContext,
    config: Config,
    client: JournalClient,
    db: Database,
    vault: SecretVault,
    limits: LoginLimits,
) -> None:
    password = message.text or ""
    await _delete_message(message)  # пароль удаляем немедленно, до любых проверок
    if _looks_like_command(password):
        raise SkipHandler

    tg_id = message.chat.id
    denial = limits.denial_reason(tg_id)
    if denial is not None:
        await state.clear()
        await message.answer(denial)
        return

    data = await state.get_data()
    username = str(data.get("username") or "").strip()
    limits.register_attempt(tg_id)
    try:
        auth = await client.login(username, password, session_key=tg_id)
    except AuthError:
        cooldown_text = limits.register_failure(tg_id)
        if cooldown_text is not None:
            await state.clear()
            await message.answer(cooldown_text)
            return
        await message.answer(
            LOGIN_FAILED_LEFT.format(left=limits.failures_left(tg_id))
        )
        return
    except JournalError as exc:
        # Сетевые проблемы не считаются неудачным входом (не тратят лимит отказов).
        log.warning("Онбординг: журнал недоступен (%s)", exc)
        await message.answer(f"Журнал недоступен: {exc}. Попробуйте позже.")
        return

    limits.register_success(tg_id)

    # Имя и группу показываем в приветствии, но не сохраняем.
    full_name = ""
    group_name = ""
    try:
        identity_session = UserSession(
            {"access_token": auth.get("access_token"), "refresh_token": auth.get("refresh_token")}
        )
        info = await client.get_user_info(identity_session, tg_id)
        full_name = str(info.get("full_name") or info.get("name") or "")
        group_name = str(info.get("group_name") or "")
    except JournalError as exc:
        log.warning("Онбординг: не удалось получить user-info (%s)", exc)

    tz_name = extract_timezone(auth.get("city_data")) or config.default_tz
    try:
        tz_name = validate_tz(tz_name)
    except ValueError:
        tz_name = config.default_tz

    secret: dict = {
        "access_token": auth.get("access_token"),
        "refresh_token": auth.get("refresh_token"),
        "username": username,
    }
    if config.store_password:
        secret["password"] = password
    await db.upsert_user(tg_id, vault.encrypt(secret), tz_name)
    await state.clear()
    log.info("Онбординг: пользователь %s подключил журнал", tg_id)
    await message.answer(
        LOGIN_SUCCESS.format(
            name=full_name or "студент",
            group_line=f"Группа: {group_name}.\n" if group_name else "",
            tz=tz_name,
            local_time=local_now(tz_name).strftime("%H:%M"),
        )
    )


@router.message(Onboarding.waiting_login)
@router.message(Onboarding.waiting_password)
async def on_non_text(message: Message) -> None:
    await message.answer("Нужен текст. Отправьте логин или пароль обычным сообщением.")
