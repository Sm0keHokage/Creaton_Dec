"""Зависимости эндпоинтов: сессия БД, текущий сотрудник, проверка ролей и внутреннего ключа."""

import hmac
from collections.abc import Callable

from fastapi import Depends, Header, HTTPException, Request, status
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.config import get_settings
from portal.db import get_session
from portal.domain.user import CurrentUser
from portal.models import Employee
from portal.services.profile import load_user

SESSION_SALT = "portal-session"


def serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().secret_key, salt=SESSION_SALT)


def issue_token(employee_id: int) -> str:
    return serializer().dumps({"eid": employee_id})


def read_token(token: str) -> int | None:
    try:
        data = serializer().loads(token, max_age=get_settings().session_ttl_hours * 3600)
    except (BadSignature, SignatureExpired):
        return None
    eid = data.get("eid") if isinstance(data, dict) else None
    return int(eid) if isinstance(eid, int) else None


def _token_from_request(request: Request) -> str | None:
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.cookies.get(get_settings().session_cookie)


async def get_current_user(request: Request, session: AsyncSession = Depends(get_session)) -> CurrentUser:
    """Сессия портала (cookie или Bearer). В режиме header логин приходит от SSO-прокси."""
    settings = get_settings()
    user: CurrentUser | None = None
    token = _token_from_request(request)
    if token:
        employee_id = read_token(token)
        if employee_id is not None:
            user = await load_user(session, employee_id)
    if user is None and settings.auth_mode == "header":
        login = request.headers.get(settings.auth_header)
        if login:
            employee_id = await session.scalar(
                select(Employee.id).where(Employee.ad_login == login.split("@")[0].split("\\")[-1].lower())
            )
            if employee_id is not None:
                user = await load_user(session, employee_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Нужно войти")
    return user


def require_roles(*roles: str) -> Callable:
    async def dependency(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not user.roles.intersection(roles):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Недостаточно прав")
        return user

    return dependency


def require_module(name: str) -> Callable:
    """Модули признания и кофе-встреч включаются флагами: выключенный модуль не отвечает."""

    async def dependency() -> None:
        if not getattr(get_settings(), f"module_{name}", False):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Модуль выключен")

    return dependency


async def require_internal_key(x_internal_key: str = Header(default="", alias="X-Internal-Key")) -> None:
    """Внутренние вызовы: rag-service, обработчик почты Итилиума. Пустой ключ в настройках закрывает их."""
    expected = get_settings().internal_api_key
    # Сравниваем байты: на str с не-ASCII символами compare_digest падает с TypeError
    if not expected or not hmac.compare_digest(x_internal_key.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверный внутренний ключ")
