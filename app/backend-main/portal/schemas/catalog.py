from typing import Any

from pydantic import BaseModel, Field

from portal.schemas.common import ApiModel


class CategoryShort(ApiModel):
    id: int
    code: str
    name: str


class CategoryOut(CategoryShort):
    description: str | None = None
    icon: str | None = None
    services_count: int
    requests_year: int


class ServiceCard(ApiModel):
    """Карточка услуги в каталоге, поиске, «Избранном», «Частых»."""

    id: int
    code: str
    name: str
    category: CategoryShort
    type: str
    type_label: str
    sla_days: int
    sla_label: str
    is_finance: bool
    external_url: str | None = None
    is_favorite: bool = False
    popularity: float = 0.0
    is_top: bool = Field(False, description="«Часто заказывают» - топ-3 категории")
    business_units: list[str] | None = Field(None, description="Коды бизнес-единиц; пусто - услуга для всех")
    available: bool = Field(
        True, description="Сотрудник может оформить услугу: она открыта для его бизнес-единицы"
    )


class FormField(ApiModel):
    name: str
    label: str
    type: str
    required: bool = False
    options: list[str] | None = None
    default: Any = None
    placeholder: str | None = None
    source: str | None = None
    profile_key: str | None = None
    value: Any = None
    hidden: bool = False
    min: int | float | None = Field(None, description="Для type=number: наименьшее значение")
    max: int | float | None = Field(None, description="Для type=number: наибольшее значение")
    integer: bool = False


class ServiceDetail(ServiceCard):
    description: str | None = None
    unavailable_reason: str | None = Field(None, description="Почему нельзя оформить, если available=false")
    form: list[FormField]
    breadcrumbs: list[dict[str, Any]]
    free_form_hint: str = "Не нашли? Опишите своими словами"


class CategoryServices(ApiModel):
    category: CategoryOut
    total: int
    items: list[ServiceCard]
    breadcrumbs: list[dict[str, Any]]
    free_form_hint: str = "Не нашли? Опишите своими словами"


class FavoritesOrder(BaseModel):
    service_ids: list[int]
