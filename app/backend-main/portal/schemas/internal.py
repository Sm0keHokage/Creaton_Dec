"""Схемы внутренних вызовов от других систем."""

from typing import Any

from pydantic import BaseModel, Field


class AutoreplyOut(BaseModel):
    service_id: int | None
    service_name: str | None
    url: str
    assistant_url: str
    reply_text: str
    steps: list[str]


class IncomingMailIn(BaseModel):
    sender: str = Field(
        max_length=320,
        # Один адрес: список через запятую или «Имя <адрес>» разослал бы автоответ нескольким получателям
        pattern=r"^[^@\s,;<>()\"']+@[^@\s,;<>()\"']+\.[^@\s,;<>()\"']+$",
        description="Адрес отправителя письма",
    )
    subject: str = Field("", max_length=1000)
    text: str = Field(min_length=1, max_length=10000)


class AutoreplyMailOut(AutoreplyOut):
    to: str
    subject: str
    text: str
    sent: bool


class ServiceCardForRag(BaseModel):
    service_id: int
    code: str
    name: str
    category_id: int
    category: str
    type: str
    synonyms: list[str]
    keywords: list[str]
    examples: list[str]
    required_fields: list[dict[str, Any]]
    auto_fields: list[str]
    sla: str
    is_finance: bool
    external_url: str | None
    business_units: list[str] | None = Field(
        None, description="Бизнес-единицы, которым доступна услуга; null - всем"
    )


class KbArticleForRag(BaseModel):
    id: int
    title: str
    text: str
    keywords: list[str]


class RagExport(BaseModel):
    cards: list[ServiceCardForRag]
    kb: list[KbArticleForRag]
