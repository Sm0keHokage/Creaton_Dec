"""Схемы внутренних вызовов от других систем."""

from typing import Any

from pydantic import BaseModel


class AutoreplyOut(BaseModel):
    service_id: int | None
    service_name: str | None
    url: str
    assistant_url: str
    reply_text: str
    steps: list[str]


class ServiceCardForRag(BaseModel):
    service_id: int
    code: str
    name: str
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


class KbArticleForRag(BaseModel):
    id: int
    title: str
    text: str
    keywords: list[str]


class RagExport(BaseModel):
    cards: list[ServiceCardForRag]
    kb: list[KbArticleForRag]
