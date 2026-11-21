"""Клиент API журнала (https://msapi.top-academy.ru/api/v2).

API стоит за DDoS-Guard, поэтому (как и в frontend/server.js):
- логин и refresh всегда идут по HTTP/1.1;
- остальные запросы — по HTTP/2 с откатом на HTTP/1.1 при 403/503
  или пустом теле у успешного POST;
- обязательны браузерные заголовки (user-agent/referer/origin) и
  accept-encoding: identity.

Токены каждого пользователя живут в UserSession и никогда не попадают
в логи и исключения.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date
from typing import Any

import httpx

from .config import Config
from .ratelimit import RateLimiter

log = logging.getLogger(__name__)

BASE_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ru_RU, ru",
    "Accept-Encoding": "identity",
    "Origin": "https://journal.top-academy.ru",
    "Referer": "https://journal.top-academy.ru/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    ),
}

# Эти пути всегда ходят по HTTP/1.1 (логика frontend/server.js: h1Request).
H1_PATHS = ("/auth/login", "/auth/refresh")

# Статусы, при которых пробуем другой протокол: страница DDoS-Guard / перегрузка.
FALLBACK_STATUSES = (403, 503)


class JournalError(Exception):
    """Сбой журнала с короткой человекочитаемой причиной (без секретов)."""


class AuthError(JournalError):
    """Журнал отклонил вход (неверный логин/пароль)."""


class SessionExpired(JournalError):
    """Refresh больше не работает — нужен повторный вход (/login)."""


class UserSession:
    """Токены одного пользователя; клиент сам обновляет их при refresh.

    Хранится в шифроб blob в базе. Пароль попадает сюда только при
    STORE_PASSWORD=true (для автоматического перелогина).
    """

    __slots__ = ("access_token", "refresh_token", "username", "password", "changed")

    def __init__(self, data: dict) -> None:
        self.access_token: str | None = data.get("access_token") or None
        self.refresh_token: str | None = data.get("refresh_token") or None
        self.username: str | None = data.get("username") or None
        self.password: str | None = data.get("password") or None
        self.changed = False

    def to_dict(self) -> dict:
        data: dict = {"access_token": self.access_token, "refresh_token": self.refresh_token}
        if self.username:
            data["username"] = self.username
        if self.password:
            data["password"] = self.password
        return data


class JournalClient:
    """Один общий HTTP-клиент (два транспорта) и общий лимитер на всех пользователей."""

    def __init__(
        self,
        config: Config,
        limiter: RateLimiter | None = None,
        h2: httpx.AsyncClient | None = None,
        h1: httpx.AsyncClient | None = None,
    ) -> None:
        self._config = config
        self._limiter = limiter or RateLimiter()
        timeout = httpx.Timeout(config.journal_timeout)
        self._h2 = h2 or httpx.AsyncClient(http2=True, timeout=timeout)
        self._h1 = h1 or httpx.AsyncClient(http2=False, timeout=timeout)
        self._locks: dict[int, asyncio.Lock] = {}

    async def aclose(self) -> None:
        await self._h2.aclose()
        await self._h1.aclose()

    def lock_for(self, session_key: int) -> asyncio.Lock:
        """Один Lock на пользователя: login/refresh не выполняются параллельно."""
        return self._locks.setdefault(session_key, asyncio.Lock())

    # --- низкий уровень -------------------------------------------------------

    async def _send(
        self,
        client: httpx.AsyncClient,
        method: str,
        url: str,
        *,
        headers: dict,
        json_body: dict | None,
        params: dict | None,
    ) -> httpx.Response:
        await self._limiter.acquire()
        return await client.request(method, url, headers=headers, json=json_body, params=params)

    @staticmethod
    def _is_post_200_empty(resp: httpx.Response) -> bool:
        return resp.status_code == 200 and not resp.content

    async def _request(
        self,
        method: str,
        path: str,
        *,
        headers: dict | None = None,
        json_body: dict | None = None,
        params: dict | None = None,
        h1: bool = False,
    ) -> httpx.Response:
        """Запрос с выбором транспорта и откатом на другой протокол при блокировке."""
        url = self._config.journal_base_url.rstrip("/") + path
        send_headers = {**BASE_HEADERS, **(headers or {})}
        force_h1 = h1 or path in H1_PATHS
        candidates = [self._h1] if force_h1 else [self._h2, self._h1]
        last_error: JournalError | None = None
        for index, client in enumerate(candidates):
            try:
                resp = await self._send(
                    client, method, url, headers=send_headers, json_body=json_body, params=params
                )
            except httpx.HTTPError as exc:
                last_error = JournalError(f"нет соединения с журналом ({type(exc).__name__})")
                log.warning("Журнал: %s %s не удался (%s)", method, path, type(exc).__name__)
                continue
            more_candidates = index < len(candidates) - 1
            blocked = resp.status_code in FALLBACK_STATUSES or (
                method == "POST" and self._is_post_200_empty(resp)
            )
            if more_candidates and blocked:
                log.info(
                    "Журнал: откат на резервный протокол для %s %s (HTTP %s)",
                    method,
                    path,
                    resp.status_code,
                )
                continue
            return resp
        raise last_error or JournalError("нет соединения с журналом")

    @staticmethod
    def _json_of(resp: httpx.Response) -> Any:
        try:
            return resp.json()
        except ValueError as exc:
            raise JournalError("некорректный ответ журнала") from exc

    @staticmethod
    def _is_json(resp: httpx.Response) -> bool:
        return "application/json" in resp.headers.get("content-type", "")

    def _auth_response(self, resp: httpx.Response, *, context: str) -> dict:
        """Разбор ответа login/refresh: JSON-отказы осмысленны, HTML — DDoS-Guard."""
        if resp.status_code == 200:
            data = self._json_of(resp)
            return data if isinstance(data, dict) else {}
        if resp.status_code in (401, 403) and self._is_json(resp):
            if context == "login":
                raise AuthError("неверный логин или пароль")
            raise SessionExpired("сессия истекла, требуется повторный вход")
        if resp.status_code in FALLBACK_STATUSES:
            raise JournalError("журнал временно блокирует запросы (DDoS-Guard)")
        detail = ""
        if self._is_json(resp):
            try:
                payload = resp.json()
                if isinstance(payload, dict):
                    detail = str(payload.get("message") or payload.get("error") or "")
            except ValueError:
                pass
        raise JournalError(
            f"журнал ответил HTTP {resp.status_code}" + (f": {detail}" if detail else "")
        )

    # --- вход и обновление токенов ---------------------------------------------

    async def login(self, username: str, password: str, session_key: int) -> dict:
        """POST /auth/login по HTTP/1.1. Ответ: access_token, refresh_token, city_data."""
        async with self.lock_for(session_key):
            resp = await self._request(
                "POST",
                "/auth/login",
                h1=True,
                json_body={
                    "application_key": self._config.application_key,
                    "id_city": None,
                    "username": username,
                    "password": password,
                },
            )
        data = self._auth_response(resp, context="login")
        if not isinstance(data.get("access_token"), str) or not data["access_token"]:
            raise AuthError("журнал не вернул токен доступа")
        return data

    async def refresh(self, session: UserSession, session_key: int) -> None:
        """POST /auth/refresh: заменить пару токенов в сессии (access живёт ~6 часов)."""
        if not session.refresh_token:
            raise SessionExpired("сессия истекла, требуется повторный вход")
        async with self.lock_for(session_key):
            resp = await self._request(
                "POST",
                "/auth/refresh",
                h1=True,
                json_body={"refresh_token": session.refresh_token},
            )
        data = self._auth_response(resp, context="refresh")
        new_access = data.get("access_token")
        if not isinstance(new_access, str) or not new_access:
            raise SessionExpired("сессия истекла, требуется повторный вход")
        session.access_token = new_access
        new_refresh = data.get("refresh_token")
        if isinstance(new_refresh, str) and new_refresh:
            session.refresh_token = new_refresh
        session.changed = True
        log.info("Журнал: токены пользователя обновлены")  # сами токены не логируем

    # --- авторизованные запросы ---------------------------------------------------

    async def _authed_get(
        self,
        session: UserSession,
        session_key: int,
        path: str,
        params: dict | None = None,
    ) -> Any:
        """GET с Bearer-токеном; при 401 — refresh (или перелогин) и один повтор."""
        if not session.access_token:
            await self.refresh(session, session_key)
        resp = await self._get_with_auth(session, session_key, path, params)
        if resp.status_code == 401:
            try:
                await self.refresh(session, session_key)
            except SessionExpired:
                if not (session.username and session.password):
                    raise
                # STORE_PASSWORD=true: автоматический перелогин
                auth = await self.login(session.username, session.password, session_key)
                session.access_token = auth.get("access_token") or None
                session.refresh_token = auth.get("refresh_token") or session.refresh_token
                session.changed = True
            resp = await self._get_with_auth(session, session_key, path, params)
        if resp.status_code == 401:
            raise SessionExpired("сессия истекла, требуется повторный вход")
        if resp.status_code != 200:
            raise JournalError(f"журнал ответил HTTP {resp.status_code}")
        return self._json_of(resp)

    async def _get_with_auth(
        self,
        session: UserSession,
        session_key: int,
        path: str,
        params: dict | None,
    ) -> httpx.Response:
        headers = {"Authorization": f"Bearer {session.access_token or ''}"}
        return await self._request("GET", path, headers=headers, params=params)

    # --- методы API -------------------------------------------------------------

    async def get_user_info(self, session: UserSession, session_key: int) -> dict:
        data = await self._authed_get(session, session_key, "/settings/user-info")
        return data if isinstance(data, dict) else {}

    async def get_schedule_for_date(
        self, session: UserSession, session_key: int, day: date
    ) -> list:
        data = await self._authed_get(
            session,
            session_key,
            "/schedule/operations/get-by-date",
            params={"date_filter": day.isoformat()},
        )
        return data if isinstance(data, list) else []

    async def get_student_visits(self, session: UserSession, session_key: int) -> list:
        data = await self._authed_get(session, session_key, "/progress/operations/student-visits")
        return data if isinstance(data, list) else []

    async def get_academic_performance(self, session: UserSession, session_key: int) -> dict:
        data = await self._authed_get(
            session, session_key, "/dashboard/progress/academic-performance"
        )
        return data if isinstance(data, dict) else {}

    async def get_attendance_statistic(self, session: UserSession, session_key: int) -> dict:
        data = await self._authed_get(
            session, session_key, "/dashboard/progress/attendance-statistic"
        )
        return data if isinstance(data, dict) else {}

    async def get_homework_counts(self, session: UserSession, session_key: int) -> Any:
        return await self._authed_get(session, session_key, "/count/homework")

    async def get_homework_current(self, session: UserSession, session_key: int) -> list:
        data = await self._authed_get(
            session,
            session_key,
            "/homework/operations/list",
            params={"status": 3, "type": 0},
        )
        return data if isinstance(data, list) else []

    async def get_report_inputs(self, session: UserSession, session_key: int) -> dict:
        """Все данные для недельного отчёта одним вызовом."""
        return {
            "visits": await self.get_student_visits(session, session_key),
            "performance": await self.get_academic_performance(session, session_key),
            "attendance": await self.get_attendance_statistic(session, session_key),
            "homework_counts": await self.get_homework_counts(session, session_key),
            "homework_list": await self.get_homework_current(session, session_key),
        }
