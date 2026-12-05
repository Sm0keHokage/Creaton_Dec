"""Инфраструктура: внутренний ключ, проверка секретов при старте, единый формат ошибок, push в фоне."""

import asyncio
import json
import logging

import pytest
from sqlalchemy import delete, select

from portal.config import get_settings
from portal.db import session_factory
from portal.exceptions import PushGone, TicketError
from portal.main import app, check_security, service_error
from portal.models import Employee, Notification, PushSubscription
from portal.services import notifications as push_service
from portal.settings import Settings

STRONG = "x" * 40


# --- проверка секретов при старте ---


def test_header_mode_refuses_default_secrets():
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        check_security(Settings(auth_mode="header", secret_key="change-me-in-env", internal_api_key=STRONG))
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        check_security(Settings(auth_mode="header", secret_key="short", internal_api_key=STRONG))
    with pytest.raises(RuntimeError, match="INTERNAL_API_KEY"):
        check_security(Settings(auth_mode="header", secret_key=STRONG, internal_api_key="change-me-internal"))
    with pytest.raises(RuntimeError, match="AUTH_MODE"):
        check_security(Settings(auth_mode="sso", secret_key=STRONG, internal_api_key=STRONG))
    check_security(Settings(auth_mode="header", secret_key=STRONG, internal_api_key=STRONG))
    check_security(Settings(auth_mode="header", secret_key=STRONG, internal_api_key=""))


def test_demo_mode_only_warns(caplog):
    settings = Settings(auth_mode="demo", secret_key="change-me", internal_api_key="change-me-internal")
    with caplog.at_level(logging.WARNING, logger="portal"):
        check_security(settings)
    assert "SECRET_KEY, INTERNAL_API_KEY" in caplog.text


async def test_service_error_handler_keeps_field_errors():
    errors = {"path": "Обязательное поле"}
    response = await service_error(None, TicketError(422, "Проверьте поля формы", errors))
    assert response.status_code == 422
    assert json.loads(response.body) == {"detail": "Проверьте поля формы", "errors": errors}


# --- API ---


async def test_empty_internal_key_denies(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "internal_api_key", "")
    assert (await client.get("/api/autoreply/link", params={"text": "x"})).status_code == 401
    denied = await client.get("/api/autoreply/link", params={"text": "x"}, headers={"X-Internal-Key": ""})
    assert denied.status_code == 401
    assert (await client.get("/api/internal/rag/export", headers={"X-Internal-Key": ""})).status_code == 401


async def test_non_ascii_internal_key_is_401(client):
    response = await client.get(
        "/api/autoreply/link", params={"text": "x"}, headers={"X-Internal-Key": "ключ".encode()}
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Неверный внутренний ключ"}


async def test_error_format(client, as_user):
    assert (await client.get("/api/me")).json() == {"detail": "Нужно войти"}
    headers = await as_user("lebedeva.k")

    missing = await client.post("/api/tickets", json={"fields": {}}, headers=headers)
    assert missing.status_code == 422
    assert missing.json() == {"detail": "Проверьте поля формы", "errors": {"service_id": "Обязательное поле"}}

    bad_query = await client.get("/api/tickets", params={"limit": 1000, "status": "lost"}, headers=headers)
    assert bad_query.status_code == 422
    errors = bad_query.json()["errors"]
    assert errors["limit"] == "Должно быть не больше 100"
    assert "status" in errors

    not_json = await client.post(
        "/api/tickets", content=b"{", headers={**headers, "Content-Type": "application/json"}
    )
    assert not_json.status_code == 422
    assert "body" in not_json.json()["errors"]


async def test_openapi_describes_errors(client):
    schema = (await client.get("/api/openapi.json")).json()
    assert "ErrorResponse" in schema["components"]["schemas"]
    assert "HTTPValidationError" not in schema["components"]["schemas"]
    ref = {"$ref": "#/components/schemas/ErrorResponse"}
    create = schema["paths"]["/api/tickets"]["post"]["responses"]
    for code in ("400", "401", "403", "404", "409", "422"):
        assert create[code]["content"]["application/json"]["schema"] == ref
    upload = schema["paths"]["/api/attachments"]["post"]["responses"]
    assert {"413", "415"} <= set(upload)


# --- push ---

ENDPOINT = "https://push.example.local/infra/"


async def _push_fixture(session) -> Notification:
    employee_id = await session.scalar(select(Employee.id).where(Employee.ad_login == "belova.o"))
    session.add_all(
        PushSubscription(employee_id=employee_id, endpoint=ENDPOINT + name, p256dh="k", auth="a")
        for name in ("ok", "gone")
    )
    notification = Notification(
        employee_id=employee_id, type="ticket_created", title="Проверка push", payload={"push": True}
    )
    session.add(notification)
    await session.commit()
    return notification


async def _cleanup(session, notification_id: int) -> None:
    await session.rollback()
    await session.execute(delete(PushSubscription).where(PushSubscription.endpoint.startswith(ENDPOINT)))
    await session.execute(delete(Notification).where(Notification.id == notification_id))
    await session.commit()


async def test_push_is_sent_after_response(client, monkeypatch):
    release = asyncio.Event()
    sent: list[str] = []

    async def slow_send(target, message):
        await release.wait()
        sent.append(target.endpoint.removeprefix(ENDPOINT))
        if target.endpoint.endswith("/gone"):
            raise PushGone(target.endpoint)
        return True

    monkeypatch.setattr(push_service, "send_push", slow_send)
    async with session_factory()() as session:
        notification = await _push_fixture(session)
        notification_id = notification.id
        try:
            push_service.start_background_push()
            try:
                # Сервис не ждёт отправки: иначе wait_for не дождался бы release
                await asyncio.wait_for(push_service.send_pending_push(session, [notification]), timeout=2)
                assert sent == []
                release.set()
            finally:
                await push_service.stop_background_push()
            assert sorted(sent) == ["gone", "ok"]
            endpoints = (
                await session.scalars(
                    select(PushSubscription.endpoint).where(PushSubscription.endpoint.startswith(ENDPOINT))
                )
            ).all()
            assert endpoints == [ENDPOINT + "ok"]
        finally:
            await _cleanup(session, notification_id)


async def test_push_inline_outside_app(client, monkeypatch):
    """В CLI и тестах (без lifespan) push уходит сразу, до возврата из send_pending_push."""
    sent: list[int] = []

    async def fast_send(target, message):
        sent.append(message["notification_id"])
        return True

    monkeypatch.setattr(push_service, "send_push", fast_send)
    async with session_factory()() as session:
        notification = await _push_fixture(session)
        notification_id = notification.id
        try:
            await push_service.send_pending_push(session, [notification])
            assert sent == [notification_id, notification_id]
        finally:
            await _cleanup(session, notification_id)


async def test_lifespan_moves_push_to_background(client):
    async with app.router.lifespan_context(app):
        assert push_service._background
    assert not push_service._background
