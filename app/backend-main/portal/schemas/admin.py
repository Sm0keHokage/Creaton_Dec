"""Схемы администрирования: категории, услуги, словарь синонимов, свободные заявки, отчёты."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from portal.schemas.common import ApiModel

# --- категории ---


class CategoryIn(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=2, max_length=255)
    description: str | None = None
    icon: str | None = Field(None, max_length=64)
    sort_order: int = 100


class CategoryPatch(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=255)
    description: str | None = None
    icon: str | None = Field(None, max_length=64)
    sort_order: int | None = None


class CategoryAdminOut(ApiModel):
    id: int
    code: str
    name: str
    description: str | None
    icon: str | None
    sort_order: int


# --- услуги ---


class ServiceIn(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    category_id: int
    name: str = Field(min_length=2, max_length=255)
    description: str | None = None
    type: Literal["broken", "new", "access", "info"]
    sla_days: int = Field(3, ge=0, le=365)
    synonyms: list[str] = []
    keywords: list[str] = []
    examples: list[str] = []
    form_schema: dict[str, Any] = {"fields": []}
    is_finance: bool = False
    business_units: list[str] | None = None
    external_url: str | None = Field(None, max_length=512)
    itilium_service_code: str | None = Field(None, max_length=128)
    is_active: bool = True


class ServicePatch(BaseModel):
    category_id: int | None = None
    name: str | None = Field(None, min_length=2, max_length=255)
    description: str | None = None
    type: Literal["broken", "new", "access", "info"] | None = None
    sla_days: int | None = Field(None, ge=0, le=365)
    synonyms: list[str] | None = None
    keywords: list[str] | None = None
    examples: list[str] | None = None
    form_schema: dict[str, Any] | None = None
    is_finance: bool | None = None
    business_units: list[str] | None = None
    external_url: str | None = Field(None, max_length=512)
    itilium_service_code: str | None = Field(None, max_length=128)
    is_active: bool | None = None


class ServiceAdminOut(ApiModel):
    id: int
    code: str
    category_id: int
    name: str
    description: str | None
    type: str
    sla_days: int
    synonyms: list[str]
    keywords: list[str]
    examples: list[str]
    form_schema: dict[str, Any]
    is_finance: bool
    business_units: list[str] | None
    external_url: str | None
    itilium_service_code: str | None
    is_active: bool


# --- словарь синонимов ---


class ClarificationOptionIn(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    service_id: int | None = None
    query: str = Field(min_length=1, max_length=200)


class SynonymIn(BaseModel):
    term: str = Field(min_length=1, max_length=255)
    service_id: int | None = None
    needs_clarification: bool = False
    clarification_options: list[ClarificationOptionIn] = []


class SynonymPatch(BaseModel):
    term: str | None = Field(None, min_length=1, max_length=255)
    service_id: int | None = None
    needs_clarification: bool | None = None
    clarification_options: list[ClarificationOptionIn] | None = None


class SynonymOut(ApiModel):
    id: int
    term: str
    service_id: int | None
    needs_clarification: bool
    clarification_options: list[dict[str, Any]]


# --- свободные заявки для 1-й линии ---


class FreeFormAdminOut(ApiModel):
    ticket: dict[str, Any]
    employee_id: int
    query_text: str | None
    description: str | None
    suggested_category_id: int | None
    category_id: int | None
    final_category_id: int | None


class ReclassifyIn(BaseModel):
    category_id: int


# --- отчёты ---


class EmptySearchRow(ApiModel):
    query: str
    example: str
    count: int
    employees: int
    last_at: datetime


class PilotMetrics(ApiModel):
    date_from: date
    date_to: date
    searches: int
    empty_searches: int
    empty_share: float
    searches_with_ticket: int
    search_to_ticket_share: float
    search_fallbacks: int
    tickets: int
    tickets_by_source: dict[str, int]
    free_form_tickets: int
    free_form_reviewed: int
    free_form_reclassified: int
    reclassified_share: float
    employees_active: int
    bot_openers: int
    bot_open_share: float
    bot_events: dict[str, int]
