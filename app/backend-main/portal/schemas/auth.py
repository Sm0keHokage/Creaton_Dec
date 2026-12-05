"""Схемы входа."""

from pydantic import BaseModel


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
