"""Вход. Демо: выбор тестовой персоны (план, раздел 5). Пилот: SSO-прокси, AUTH_MODE=header."""

import json
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.api.deps import issue_token
from portal.config import BASE_DIR, get_settings
from portal.db import get_session
from portal.models import Employee
from portal.schemas.common import OkResponse

router = APIRouter(prefix="/auth", tags=["Вход"])


class Persona(BaseModel):
    ad_login: str
    fio: str
    title: str
    description: str
    department: str | None


class LoginIn(BaseModel):
    ad_login: str


class LoginOut(BaseModel):
    token: str
    token_type: str = "bearer"
    expires_in: int


@lru_cache
def persona_meta() -> list[dict]:
    path = BASE_DIR / "data" / "demo" / "personas.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def _demo_only() -> None:
    if get_settings().auth_mode != "demo":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Вход через тестовые персоны выключен")


@router.get("/personas", response_model=list[Persona], summary="Тестовые персоны для входа (демо)")
async def personas(session: AsyncSession = Depends(get_session)) -> list[Persona]:
    _demo_only()
    meta = persona_meta()
    logins = [m["ad_login"] for m in meta]
    employees = {
        e.ad_login: e
        for e in (await session.scalars(select(Employee).where(Employee.ad_login.in_(logins)))).all()
    }
    return [
        Persona(
            ad_login=m["ad_login"],
            fio=employees[m["ad_login"]].fio,
            title=m["title"],
            description=m["description"],
            department=employees[m["ad_login"]].department.name
            if employees[m["ad_login"]].department
            else None,
        )
        for m in meta
        if m["ad_login"] in employees and employees[m["ad_login"]].is_active
    ]


@router.post("/login", response_model=LoginOut, summary="Вход тестовой персоной (демо)")
async def login(body: LoginIn, response: Response, session: AsyncSession = Depends(get_session)) -> LoginOut:
    _demo_only()
    settings = get_settings()
    employee = await session.scalar(select(Employee).where(Employee.ad_login == body.ad_login))
    if employee is None or not employee.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Сотрудник не найден")
    token = issue_token(employee.id)
    ttl = settings.session_ttl_hours * 3600
    response.set_cookie(
        settings.session_cookie,
        token,
        max_age=ttl,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return LoginOut(token=token, expires_in=ttl)


@router.post("/logout", response_model=OkResponse, summary="Выход: cookie сессии удаляется")
async def logout(response: Response) -> OkResponse:
    response.delete_cookie(get_settings().session_cookie, path="/")
    return OkResponse()
