"""Планировщик рассылок: тик раз в 60 секунд, очередь, 3 воркера, повторы.

Логика:
- одна задача раз в 60 секунд обходит активных пользователей; для каждого
  считает локальное время через zoneinfo; окно 07:00–10:00 (в 3 часа) нужно,
  чтобы после перезапуска бота рассылка догоняла;
- в понедельник после успешной отправки расписания отдельным сообщением
  идёт недельный отчёт за прошёдшую неделю (пн–вс);
- очередь asyncio.Queue и 3 воркера; глобальный лимит запросов к API —
  общий RateLimiter (~5 в секунду) плюс случайная пауза между пользователями;
- при сбое API — до 3 попыток в разные тики (через ~5 и ~15 минут), после
  этого ОДНО короткое сообщение с причиной;
- если refresh перестал работать — один раз в сутки «Сессия истекла,
  отправьте /login», и до повторного входа ничего не рассылается;
- Forbidden от Telegram (пользователь заблокировал бота) — запись удаляется.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from .config import Config
from .crypto import CryptoError, SecretVault
from .db import Database
from .formatting import report_parts, schedule_parts
from .journal_client import JournalClient, JournalError, UserSession
from .messages import REPORT_FAILED, SCHEDULE_FAILED, SESSION_EXPIRED
from .report import build_report
from .schedule import (
    last_week_range,
    local_date,
    local_now,
    normalize_lessons,
    should_send_morning,
)

log = logging.getLogger(__name__)

TICK_SECONDS = 60
WORKER_COUNT = 3
MAX_ATTEMPTS = 3  # всего попыток: первая + повтор через ~5 мин и ~15 мин
RETRY_DELAYS_SEC = (5 * 60, 15 * 60)
USER_PAUSE_RANGE = (0.3, 1.2)  # случайная пауза между пользователями, сек
QUEUE_SIZE = 500


class BotBlocked(Exception):
    """Внутренний сигнал: Telegram вернул Forbidden, пользователь удалён."""


@dataclass
class _Retry:
    kind: str  # "morning" | "report"
    tg_id: int
    attempts: int
    next_try: float  # time.monotonic()
    reason: str


class DispatchScheduler:
    """Ежеминутный обход пользователей + очередь доставки и повторы."""

    def __init__(
        self,
        bot: Bot,
        db: Database,
        vault: SecretVault,
        client: JournalClient,
        config: Config,
    ) -> None:
        self._bot = bot
        self._db = db
        self._vault = vault
        self._client = client
        self._config = config
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._pending: set[tuple[int, str]] = set()  # поставлено в очередь / в работе
        self._retries: dict[tuple[int, str], _Retry] = {}
        self._workers: list[asyncio.Task] = []
        self._scheduler: AsyncIOScheduler | None = None
        self._sent = 0
        self._failed = 0
        self.last_summary: dict | None = None  # сводка последнего тика для /stats

    # --- жизненный цикл -----------------------------------------------------

    async def start(self) -> None:
        self._scheduler = AsyncIOScheduler(timezone=ZoneInfo("UTC"))
        self._scheduler.add_job(
            self.tick,
            "interval",
            seconds=TICK_SECONDS,
            id="dispatch_tick",
            coalesce=True,
            max_instances=1,
            misfire_grace_time=30,
            replace_existing=True,
            next_run_time=datetime.now(timezone.utc),  # первый тик сразу после старта
        )
        self._scheduler.start()
        self._workers = [
            asyncio.create_task(self._worker(index), name=f"dispatch-worker-{index}")
            for index in range(WORKER_COUNT)
        ]
        log.info("Планировщик рассылок запущен: тик %d с, воркеров %d", TICK_SECONDS, WORKER_COUNT)

    async def stop(self) -> None:
        if self._scheduler is not None:
            self._scheduler.shutdown(wait=False)
            self._scheduler = None
        for task in self._workers:
            task.cancel()
        for task in self._workers:
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._workers.clear()

    # --- тик ------------------------------------------------------------------

    async def tick(self) -> None:
        now_utc = datetime.now(timezone.utc)
        # 1) повторные попытки в разные тики (~5 и ~15 минут после сбоя)
        for key, retry in list(self._retries.items()):
            if retry.next_try <= time.monotonic():
                self._retries.pop(key, None)
                self._enqueue(retry.tg_id, retry.kind, retry.attempts + 1)
        # 2) плановый обход активных пользователей
        try:
            users = await self._db.all_users()
        except Exception:  # noqa: BLE001
            log.exception("Не удалось прочитать пользователей из базы")
            return
        for user in users:
            if should_send_morning(user, now_utc):
                self._enqueue(user["tg_id"], "morning", 1)
        # 3) сводка для /stats
        self.last_summary = {
            "date": now_utc.date().isoformat(),
            "sent": self._sent,
            "failed": self._failed,
            "pending": len(self._pending) + len(self._retries),
        }
        self._sent = 0
        self._failed = 0

    def _enqueue(self, tg_id: int, kind: str, attempts: int) -> None:
        key = (tg_id, kind)
        if key in self._pending:
            return
        try:
            self._queue.put_nowait((tg_id, kind, attempts))
            self._pending.add(key)
        except asyncio.QueueFull:
            log.warning("Очередь рассылки переполнена — %s (%s) пропущен в этом тике", tg_id, kind)

    # --- воркеры ---------------------------------------------------------------

    async def _worker(self, index: int) -> None:
        while True:
            tg_id, kind, attempts = await self._queue.get()
            try:
                # небольшая случайная пауза, чтобы запросы не шли залпом
                await asyncio.sleep(random.uniform(*USER_PAUSE_RANGE))
                await self._process(tg_id, kind, attempts)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 — воркер не должен умирать
                log.exception("Рассылка: необработанная ошибка для %s (%s)", tg_id, kind)
            finally:
                self._queue.task_done()

    async def _process(self, tg_id: int, kind: str, attempts: int) -> None:
        key = (tg_id, kind)
        try:
            user = await self._db.get_user(tg_id)
        except Exception:  # noqa: BLE001
            log.exception("Рассылка: не удалось прочитать пользователя %s", tg_id)
            self._pending.discard(key)
            return
        if user is None:  # удалил себя (/logout) пока стоял в очереди
            self._pending.discard(key)
            return
        try:
            session = UserSession(self._vault.decrypt(user["secret_blob"]))
            if kind == "morning":
                await self._deliver_morning(user, session)
                await self._maybe_chain_report(user, session)
            else:
                await self._deliver_report(user, session)
        except BotBlocked:
            self._finish(key)
            return
        except SessionExpired:
            self._finish(key)
            await self._notify_expired(user)
            return
        except CryptoError:
            self._finish(key)
            log.error("Ключ шифрования не подходит к данным пользователя %s", tg_id)
            await self._notify_expired(user)
            return
        except JournalError as exc:
            await self._register_failure(tg_id, kind, attempts, str(exc))
            return
        except Exception:  # noqa: BLE001
            self._finish(key)
            log.exception("Рассылка %s для %s: непредвиденная ошибка", kind, tg_id)
            return
        # успех
        self._finish(key)
        if session.changed:  # клиент обновил токены — сохраняем
            await self._db.update_secret(tg_id, self._vault.encrypt(session.to_dict()))
        self._sent += 1

    def _finish(self, key: tuple[int, str]) -> None:
        self._pending.discard(key)
        self._retries.pop(key, None)

    # --- доставка ----------------------------------------------------------------

    async def _deliver_morning(self, user: dict, session: UserSession) -> None:
        tg_id = user["tg_id"]
        tz_name = str(user["tz"])
        day = local_date(tz_name)
        raw_lessons = await self._client.get_schedule_for_date(session, tg_id, day)
        lessons = normalize_lessons(raw_lessons, tz_name)
        for part in schedule_parts("на сегодня", day, lessons):
            await self._send(user, part)
        await self._db.mark_morning_sent(tg_id, day.isoformat())
        log.info("Рассылка: расписание отправлено %s (пар: %d)", tg_id, len(lessons))

    async def _maybe_chain_report(self, user: dict, session: UserSession) -> None:
        """В понедельник сразу после расписания — недельный отчёт (отдельным сообщением)."""
        tg_id = user["tg_id"]
        moment = local_now(str(user["tz"]))
        today = moment.date().isoformat()
        if (
            not user["report_on"]
            or moment.weekday() != 0
            or user.get("last_report_date") == today
        ):
            return
        try:
            await self._deliver_report(user, session)
            await self._db.mark_report_sent(tg_id, today)
            log.info("Рассылка: недельный отчёт отправлен %s", tg_id)
        except BotBlocked:
            pass  # пользователь уже удалён из базы
        except SessionExpired:
            await self._notify_expired(user)
        except JournalError as exc:
            await self._register_failure(tg_id, "report", attempts=1, reason=str(exc))

    async def _deliver_report(self, user: dict, session: UserSession) -> None:
        tg_id = user["tg_id"]
        today = local_date(str(user["tz"]))
        start, end = last_week_range(today)
        inputs = await self._client.get_report_inputs(session, tg_id)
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
            await self._send(user, part)

    async def _send(self, user: dict, text: str) -> None:
        try:
            await self._bot.send_message(user["tg_id"], text)
        except TelegramForbiddenError:
            await self._db.delete_user(user["tg_id"])
            log.info("Пользователь %s заблокировал бота — запись удалена", user["tg_id"])
            raise BotBlocked() from None

    # --- сбои и сессии ---------------------------------------------------------------

    async def _register_failure(self, tg_id: int, kind: str, attempts: int, reason: str) -> None:
        key = (tg_id, kind)
        self._pending.discard(key)
        if attempts >= MAX_ATTEMPTS:
            self._retries.pop(key, None)
            self._failed += 1
            text = (
                SCHEDULE_FAILED.format(reason=reason)
                if kind == "morning"
                else REPORT_FAILED.format(reason=reason)
            )
            user = await self._db.get_user(tg_id)
            if user is not None:
                try:
                    await self._send(user, text)
                except BotBlocked:
                    pass
                except Exception:  # noqa: BLE001
                    log.exception("Не удалось сообщить об ошибке рассылки пользователю %s", tg_id)
            log.warning("Рассылка %s для %s: попытки исчерпаны (%s)", kind, tg_id, reason)
            return
        delay = RETRY_DELAYS_SEC[min(attempts - 1, len(RETRY_DELAYS_SEC) - 1)]
        self._retries[key] = _Retry(
            kind=kind, tg_id=tg_id, attempts=attempts, next_try=time.monotonic() + delay, reason=reason
        )
        log.info(
            "Рассылка %s для %s не удалась (%s) — повтор через %d с", kind, tg_id, reason, delay
        )

    async def _notify_expired(self, user: dict) -> None:
        """«Сессия истекла, отправьте /login» — один раз в сутки; до входа не рассылаем."""
        tg_id = user["tg_id"]
        today = local_date(str(user["tz"])).isoformat()
        if user.get("expired_notified_date") == today:
            return
        try:
            await self._bot.send_message(tg_id, SESSION_EXPIRED)
        except TelegramForbiddenError:
            await self._db.delete_user(tg_id)
            return
        except Exception:  # noqa: BLE001
            log.exception("Не удалось предупредить пользователя %s об истёкшей сессии", tg_id)
            return
        await self._db.mark_expired_notified(tg_id, today)
        log.info("Пользователю %s отправлено предупреждение об истёкшей сессии", tg_id)
