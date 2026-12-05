"""Схемы администрирования: категории, услуги, словарь синонимов, свободные заявки, отчёты."""

from datetime import date, datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, Field, StrictBool, StrictFloat, StrictInt, model_validator

from portal.domain.user import PROFILE_KEYS
from portal.schemas.common import ApiModel
from portal.seed.catalog_structure import PROFILE_FIELDS

PROFILE_NAMES = frozenset(f["name"] for f in PROFILE_FIELDS)
# Граница или значение числового поля: число или год-макрос, который портал вычисляет сам
YearMacro = Literal["$this_year", "$last_year"]
NumberBound = StrictInt | StrictFloat | YearMacro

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


class FormFieldIn(BaseModel):
    """Поле form_schema. Те же ключи фронтенд получает в карточке услуги (FormField); лишние не запрещены."""

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    label: str = Field(min_length=1, max_length=255)
    type: Literal["text", "textarea", "select", "number", "date", "file", "checkbox"]
    required: StrictBool = False
    options: list[str] | None = None
    default: Any = None
    placeholder: str | None = None
    source: Literal["profile"] | None = None
    profile_key: str | None = None
    # только для type=number: границы и «только целое»
    min: NumberBound | None = None
    max: NumberBound | None = None
    integer: StrictBool = False

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.type == "number":
            self._number_rules()
        elif self.min is not None or self.max is not None or self.integer:
            raise ValueError("min, max и integer бывают только у числового поля")
        if self.type == "select":
            if not self.options:
                raise ValueError("у списка нужны варианты options")
            if self.default is not None and self.default not in self.options:
                raise ValueError("значение по умолчанию должно быть среди options")
        if self.source == "profile":
            key = self.profile_key or self.name
            if key not in PROFILE_KEYS:
                raise ValueError(f"в профиле нет значения {key}")
        elif self.name in PROFILE_NAMES:
            raise ValueError(f"{self.name} подставляется из профиля: укажите source=profile")
        return self

    def _number_rules(self) -> None:
        # Строка вместо числа в min/max/default ломает подачу заявки по услуге (сравнение str и float)
        default = self.default
        if default is not None and (isinstance(default, bool) or not isinstance(default, int | float)):
            if default not in ("$this_year", "$last_year"):
                raise ValueError("значение по умолчанию числового поля - число или $this_year/$last_year")
        year = date.today().year
        macros = {"$this_year": year, "$last_year": year - 1}
        low, high = macros.get(self.min, self.min), macros.get(self.max, self.max)
        if low is not None and high is not None and low > high:
            raise ValueError("min больше max")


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
    id: int | None = Field(
        description="Нет у синонимов из карточки услуги: их правят через PUT /admin/services/{id}/synonyms"
    )
    term: str
    service_id: int | None
    needs_clarification: bool = False
    clarification_options: list[dict[str, Any]] = []
    source: Literal["dictionary", "card"] = Field(
        "dictionary",
        description="dictionary - словарь 1-й линии, card - стартовые синонимы в карточке услуги",
    )


class CardSynonymsIn(BaseModel):
    synonyms: list[str] = Field(max_length=300)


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
    source: str = Field(
        description="search - поиск портала, autoreply - письмо в поддержку (начало текста), bot - Помощник"
    )
    query: str
    example: str
    count: int
    employees: int
    last_at: datetime


class CorrectionRow(ApiModel):
    """ИИ-13, ИИ-22: запрос, где услугу или категорию исправили."""

    kind: Literal["employee", "first_line"] = Field(
        description="employee - заявка не на ту услугу, что предложили поиск или Помощник; "
        "first_line - 1-я линия сменила категорию свободной заявки"
    )
    source: str = Field(description="employee: search или bot; first_line: источник заявки")
    query: str = Field(description="Текст запроса или начало свободной заявки")
    created_at: datetime
    suggested_service_id: int | None = Field(
        description="Поиск - первая услуга выдачи, Помощник - выбор ассистента"
    )
    suggested_service: str | None
    chosen_service_id: int | None = Field(description="Услуга заявки; пусто - заявка в свободной форме")
    chosen_service: str | None
    category_from_id: int | None
    category_from: str | None
    category_to_id: int | None
    category_to: str | None
    ticket_id: int | None


class PilotMetrics(ApiModel):
    date_from: date
    date_to: date
    searches: int
    empty_searches: int
    empty_share: float
    searches_with_ticket: int
    search_to_ticket_share: float
    search_sessions: int = Field(description="Поиски сотрудника с паузами не дольше SEARCH_SESSION_MINUTES")
    sessions_with_ticket: int
    session_to_ticket_share: float = Field(description="Доля поисковых сессий, завершённых заявкой (ТЗ 1.5)")
    search_fallbacks: int
    tickets: int
    tickets_by_source: dict[str, int]
    free_form_tickets: int
    free_form_reviewed: int
    free_form_reclassified: int
    reclassified_share: float
    employees_active: int
    portal_users: int = Field(description="Пользователи портала за период: поиск, заявка или событие бота")
    bot_openers: int = Field(description="Сотрудники с любым событием бота за период")
    bot_open_share: float = Field(description="Доля открывших бота среди пользователей портала (8.3)")
    bot_open_share_all: float = Field(description="Доля открывших бота среди всех активных сотрудников")
    bot_events: dict[str, int]
