"""Тесты JournalClient на подменённых транспортах (httpx.MockTransport):
логин по HTTP/1.1, откат h2→h1 при 403/503/пустом 200 POST, refresh,
автоперелогин при сохранённом пароле, защитные ошибки."""

import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet

from app.config import Config
from app.journal_client import (
    AuthError,
    JournalClient,
    JournalError,
    SessionExpired,
    UserSession,
)
from app.ratelimit import RateLimiter

DAY = date(2026, 11, 16)


def make_config(**overrides) -> Config:
    values = dict(
        bot_token="t",
        encryption_key=Fernet.generate_key(),
        default_tz="Europe/Moscow",
        store_password=False,
        admin_id=None,
        application_key="test-app-key",
        db_path=Path("/tmp/unused.db"),
    )
    values.update(overrides)
    return Config(**values)


def build_client(h2_handler, h1_handler):
    """Клиент с двумя подменёнными транспортами и журналом вызовов.

    calls["h2"]/calls["h1"]: (method, path, headers, body).
    """
    calls = {"h2": [], "h1": []}

    def wrap(name, handler):
        def inner(request: httpx.Request) -> httpx.Response:
            calls[name].append(
                (request.method, request.url.path, request.headers, request.content or b"")
            )
            return handler(request)

        return inner

    h2 = httpx.AsyncClient(transport=httpx.MockTransport(wrap("h2", h2_handler)))
    h1 = httpx.AsyncClient(transport=httpx.MockTransport(wrap("h1", h1_handler)))
    client = JournalClient(make_config(), RateLimiter(rate=10_000), h2=h2, h1=h1)
    return client, calls


def json_response(status: int, payload) -> httpx.Response:
    return httpx.Response(status, json=payload)


# --- логин ------------------------------------------------------------------------


async def test_login_over_h1_with_headers_and_body():
    def h2_handler(request):
        return httpx.Response(500)  # логин сюда доходить не должен

    def h1_handler(request):
        return json_response(
            200,
            {"access_token": "a1", "refresh_token": "r1", "city_data": {"time_zone": "Asia/Yekaterinburg"}},
        )

    client, calls = build_client(h2_handler, h1_handler)
    try:
        auth = await client.login("student", "secret", session_key=1)
    finally:
        await client.aclose()
    assert auth["access_token"] == "a1"
    assert calls["h2"] == []  # логин не идёт по HTTP/2
    method, path, headers, body = calls["h1"][0]
    assert (method, path) == ("POST", "/api/v2/auth/login")
    assert headers.get("origin") == "https://journal.top-academy.ru"
    assert headers.get("referer") == "https://journal.top-academy.ru/"
    assert headers.get("accept-encoding") == "identity"
    assert headers.get("user-agent")
    assert json.loads(body) == {
        "application_key": "test-app-key",
        "id_city": None,
        "username": "student",
        "password": "secret",
    }


async def test_login_wrong_credentials():
    def h1_handler(request):
        return json_response(401, {"message": "Неверный логин или пароль"})

    client, _ = build_client(lambda request: httpx.Response(500), h1_handler)
    with pytest.raises(AuthError):
        await client.login("bad", "bad", session_key=1)
    await client.aclose()


async def test_login_blocked_by_ddos_guard():
    def h1_handler(request):
        return httpx.Response(403, text="<html>DDoS-Guard challenge</html>")

    client, _ = build_client(lambda request: httpx.Response(500), h1_handler)
    with pytest.raises(JournalError) as exc_info:
        await client.login("x", "y", session_key=1)
    await client.aclose()
    assert "DDoS-Guard" in str(exc_info.value)


# --- расписание: h2 и откат -------------------------------------------------------------


async def test_get_schedule_over_h2():
    def h2_handler(request):
        assert request.headers.get("authorization") == "Bearer a1"
        assert request.url.params.get("date_filter") == DAY.isoformat()
        return json_response(200, [{"lesson": 1, "subject_name": "Математика"}])

    client, calls = build_client(h2_handler, lambda request: httpx.Response(500))
    session = UserSession({"access_token": "a1", "refresh_token": "r1"})
    try:
        lessons = await client.get_schedule_for_date(session, 1, DAY)
    finally:
        await client.aclose()
    assert lessons == [{"lesson": 1, "subject_name": "Математика"}]
    assert [path for _, path, _, _ in calls["h1"]] == []


async def test_fallback_h2_to_h1_on_403():
    h2_calls = {"count": 0}

    def h2_handler(request):
        h2_calls["count"] += 1
        return httpx.Response(403, text="blocked")

    def h1_handler(request):
        return json_response(200, [{"lesson": 1, "subject_name": "Математика"}])

    client, calls = build_client(h2_handler, h1_handler)
    session = UserSession({"access_token": "a1", "refresh_token": "r1"})
    try:
        lessons = await client.get_schedule_for_date(session, 1, DAY)
    finally:
        await client.aclose()
    assert h2_calls["count"] == 1
    assert len(lessons) == 1
    assert [path for _, path, _, _ in calls["h1"]].count("/api/v2/schedule/operations/get-by-date") == 1


async def test_fallback_h2_to_h1_on_503():
    def h2_handler(request):
        return httpx.Response(503)

    def h1_handler(request):
        return json_response(200, [{"lesson": 1, "subject_name": "Математика"}])

    client, _ = build_client(h2_handler, h1_handler)
    session = UserSession({"access_token": "a1", "refresh_token": "r1"})
    try:
        lessons = await client.get_schedule_for_date(session, 1, DAY)
    finally:
        await client.aclose()
    assert len(lessons) == 1


async def test_fallback_on_post_200_empty_body():
    def h2_handler(request):
        return httpx.Response(200, content=b"")  # пустое тело у POST — признак блокировки

    def h1_handler(request):
        return json_response(200, {"ok": True})

    client, calls = build_client(h2_handler, h1_handler)
    try:
        resp = await client._request("POST", "/other/endpoint", json_body={"x": 1})
    finally:
        await client.aclose()
    assert resp.status_code == 200 and resp.json() == {"ok": True}
    h2_paths = [path for _, path, _, _ in calls["h2"]]
    h1_paths = [path for _, path, _, _ in calls["h1"]]
    assert h2_paths.count("/api/v2/other/endpoint") == 1
    assert h1_paths.count("/api/v2/other/endpoint") == 1


async def test_network_error_falls_back_to_h1():
    def h2_handler(request):
        raise httpx.ConnectError("boom", request=request)

    def h1_handler(request):
        return json_response(200, {"full_name": "Иван"})

    client, _ = build_client(h2_handler, h1_handler)
    session = UserSession({"access_token": "a1", "refresh_token": "r1"})
    try:
        info = await client.get_user_info(session, 1)
    finally:
        await client.aclose()
    assert info["full_name"] == "Иван"


async def test_all_transports_fail():
    def h2_handler(request):
        return httpx.Response(500)

    def h1_handler(request):
        return httpx.Response(502)

    client, _ = build_client(h2_handler, h1_handler)
    session = UserSession({"access_token": "a1", "refresh_token": "r1"})
    with pytest.raises(JournalError):
        await client.get_schedule_for_date(session, 1, DAY)
    await client.aclose()


# --- refresh и перелогин -------------------------------------------------------------------


async def test_401_refreshes_tokens_and_retries():
    h2_gets = {"count": 0}

    def h2_handler(request):
        h2_gets["count"] += 1
        expected = "Bearer a1" if h2_gets["count"] == 1 else "Bearer a2"
        assert request.headers.get("authorization") == expected
        if h2_gets["count"] == 1:
            return json_response(401, {"message": "token expired"})
        return json_response(200, [{"date_visit": "2026-11-10", "status_was": 1}])

    def h1_handler(request):
        assert (request.method, request.url.path) == ("POST", "/api/v2/auth/refresh")
        assert json.loads(request.content) == {"refresh_token": "r1"}
        return json_response(200, {"access_token": "a2", "refresh_token": "r2"})

    client, calls = build_client(h2_handler, h1_handler)
    session = UserSession({"access_token": "a1", "refresh_token": "r1"})
    try:
        visits = await client.get_student_visits(session, 1)
    finally:
        await client.aclose()
    assert visits == [{"date_visit": "2026-11-10", "status_was": 1}]
    assert session.access_token == "a2" and session.refresh_token == "r2"
    assert session.changed is True
    assert h2_gets["count"] == 2
    assert [path for _, path, _, _ in calls["h1"]] == ["/api/v2/auth/refresh"]


async def test_dead_session_raises_session_expired():
    def h2_handler(request):
        return json_response(401, {})

    def h1_handler(request):
        return json_response(401, {"message": "refresh expired"})

    client, _ = build_client(h2_handler, h1_handler)
    session = UserSession({"access_token": "a1", "refresh_token": "r1"})
    with pytest.raises(SessionExpired):
        await client.get_schedule_for_date(session, 1, DAY)
    await client.aclose()


async def test_refresh_without_token_raises_immediately():
    client, _ = build_client(
        lambda request: httpx.Response(500), lambda request: httpx.Response(500)
    )
    session = UserSession({})
    with pytest.raises(SessionExpired):
        await client.get_schedule_for_date(session, 1, DAY)
    await client.aclose()


async def test_auto_relogin_with_stored_password():
    h2_gets = {"count": 0}
    logins = {"count": 0}

    def h2_handler(request):
        h2_gets["count"] += 1
        if h2_gets["count"] == 1:
            return json_response(401, {})
        return json_response(200, [{"lesson": 2, "subject_name": "Физика"}])

    def h1_handler(request):
        path = request.url.path
        if path == "/api/v2/auth/refresh":
            return json_response(401, {"message": "refresh expired"})
        if path == "/api/v2/auth/login":
            logins["count"] += 1
            body = json.loads(request.content)
            assert body["username"] == "student" and body["password"] == "pw"
            return json_response(200, {"access_token": "a3", "refresh_token": "r3"})
        return httpx.Response(404)

    client, _ = build_client(h2_handler, h1_handler)
    session = UserSession(
        {"access_token": "a1", "refresh_token": "r1", "username": "student", "password": "pw"}
    )
    try:
        lessons = await client.get_schedule_for_date(session, 1, DAY)
    finally:
        await client.aclose()
    assert lessons == [{"lesson": 2, "subject_name": "Физика"}]
    assert session.access_token == "a3"
    assert session.changed is True
    assert logins["count"] == 1


# --- отчёт -----------------------------------------------------------------------------------


async def test_report_inputs_all_endpoints():
    def h2_handler(request):
        path = request.url.path
        if path == "/api/v2/progress/operations/student-visits":
            return json_response(200, [{"date_visit": "2026-11-10", "status_was": 1}])
        if path == "/api/v2/dashboard/progress/academic-performance":
            return json_response(200, {"totalMonth": 4.5})
        if path == "/api/v2/dashboard/progress/attendance-statistic":
            return json_response(200, {"statWeek": 90})
        if path == "/api/v2/count/homework":
            return json_response(200, {"3": 2})
        if path == "/api/v2/homework/operations/list":
            assert request.url.params.get("status") == "3"
            assert request.url.params.get("type") == "0"
            return json_response(
                200, [{"name_spec": "Алгебра", "theme": "Т", "overdue_time": "2026-11-20 23:59"}]
            )
        return httpx.Response(404)

    client, _ = build_client(h2_handler, lambda request: httpx.Response(500))
    session = UserSession({"access_token": "a1", "refresh_token": "r1"})
    try:
        inputs = await client.get_report_inputs(session, 1)
    finally:
        await client.aclose()
    assert set(inputs) == {
        "visits",
        "performance",
        "attendance",
        "homework_counts",
        "homework_list",
    }
    assert inputs["visits"][0]["status_was"] == 1
    assert inputs["homework_list"][0]["name_spec"] == "Алгебра"
