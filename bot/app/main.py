"""Точка входа бота. Запуск: `python -m app` из каталога bot/."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramUnauthorizedError
from aiogram.types.error_event import ErrorEvent
from aiogram.client.session.aiohttp import AiohttpSession
from .config import Config, ConfigError, load_config
from .crypto import SecretVault
from .db import Database
from .handlers import commands, onboarding, settings
from .journal_client import JournalClient
from .messages import INTERNAL_ERROR
from .ratelimit import RateLimiter
from .scheduler import DispatchScheduler

log = logging.getLogger(__name__)


def setup_logging(bot_token: str) -> None:
    """Логи в консоль; токен бота маскируется, секреты пользователей не логируются."""

    class MaskSecret(logging.Filter):
        def filter(self, record: logging.LogRecord) -> bool:
            message = record.getMessage()
            if bot_token and bot_token in message:
                record.msg = message.replace(bot_token, "***")
                record.args = None
            return True

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    for handler in logging.getLogger().handlers:
        handler.addFilter(MaskSecret())
    for noisy in ("aiogram.event", "httpx", "apscheduler"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


async def on_error(event: ErrorEvent) -> bool:
    """Глобальный обработчик dp.errors: одна ошибка не роняет бота."""
    log.error("Необработанная ошибка при обработке апдейта", exc_info=event.exception)
    message = event.update.message
    if message is not None:
        try:
            await message.answer(INTERNAL_ERROR)
        except Exception:  # noqa: BLE001
            log.exception("Не удалось отправить сообщение об ошибке")
    return True


async def run(config: Config) -> None:
    db = Database(config.db_path)
    await db.connect()
    vault = SecretVault(config.encryption_key)
    client = JournalClient(config, RateLimiter())
    """ bot = Bot(token=config.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML)) """
    session = AiohttpSession(proxy="socks5://happ-socks:IYHDct9zXrFe@127.0.0.1:10808")
    bot = Bot(
        token=config.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        session=session,
    )
    dp = Dispatcher()
    dp["config"] = config
    dp["db"] = db
    dp["vault"] = vault
    dp["client"] = client
    dp["limits"] = onboarding.LoginLimits()
    dp.include_routers(onboarding.router, commands.router, settings.router)
    dp.errors.register(on_error)

    dispatch = DispatchScheduler(bot, db, vault, client, config)
    dp["dispatch"] = dispatch
    try:
        await dispatch.start()
        await bot.delete_webhook(drop_pending_updates=True)
        log.info(
            "Бот запущен (публичный): store_password=%s, default_tz=%s, admin_id=%s",
            config.store_password,
            config.default_tz,
            config.admin_id,
        )
        # SIGINT/SIGTERM обрабатывает aiogram (handle_signals=True по умолчанию)
        await dp.start_polling(bot)
    finally:
        await dispatch.stop()
        await client.aclose()
        await db.close()
        log.info("Бот остановлен")


def main() -> None:
    try:
        config = load_config()
    except ConfigError as exc:
        raise SystemExit(f"Ошибка конфигурации: {exc}") from None
    setup_logging(config.bot_token)
    try:
        asyncio.run(run(config))
    except TelegramUnauthorizedError:
        raise SystemExit(
            "TELEGRAM_BOT_TOKEN недействителен — проверьте токен у @BotFather"
        ) from None
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
