import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from portal.schemas.catalog import CategoryShort, ServiceCard, ServiceDetail
from portal.schemas.common import ApiModel


class Stage(ApiModel):
    index: int = Field(description="0 - аннулирована, 1 - принята, 2 - в работе, 3 - выполнена")
    total: int = 3
    label: str


class AttachmentOut(ApiModel):
    id: uuid.UUID
    filename: str
    content_type: str
    size: int


class StatusHistoryItem(ApiModel):
    status: str
    status_label: str
    comment: str | None = None
    author: str | None = None
    created_at: datetime


class TicketShort(ApiModel):
    id: int
    number: str | None
    title: str
    status: str
    status_label: str
    stage: Stage
    waiting_for_user: bool = Field(description="«Запрос данных» или «На проверке» - ждёт ответа сотрудника")
    is_free_form: bool
    service_id: int | None
    created_at: datetime
    due_at: datetime | None
    can_repeat: bool


class TicketOut(TicketShort):
    service: ServiceCard | None = None
    category: CategoryShort | None = None
    fields: dict[str, Any]
    query_text: str | None = None
    description: str | None = None
    urgency: str
    executor_name: str | None = None
    executor_id: int | None = None
    closed_at: datetime | None = None
    updated_at: datetime
    source: str
    history: list[StatusHistoryItem] = []
    attachments: list[AttachmentOut] = []
    rating: int | None = Field(None, description="Оценка сотрудника 1–5 после выполнения")
    can_thank_executor: bool = Field(
        False, description="Кнопка «Поблагодарить исполнителя» в выполненной заявке"
    )


class TicketCreate(BaseModel):
    service_id: int
    fields: dict[str, Any] = {}
    attachment_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    search_id: int | None = Field(None, description="Из какой поисковой выдачи пришли")
    repeat_of_id: int | None = None


class FreeFormCreate(BaseModel):
    text: str = Field(min_length=3, max_length=2000, description="Текст запроса, предзаполняется из поиска")
    description: str | None = Field(None, max_length=8000)
    urgency: str = Field("normal", pattern="^(normal|high)$")
    category_id: int | None = Field(None, description="Категория, если сотрудник изменил предложенную")
    attachment_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    search_id: int | None = None


class TicketCreated(ApiModel):
    ticket: TicketOut
    message: str


class CategorySuggestion(ApiModel):
    category: CategoryShort | None


class RepeatPrefill(ApiModel):
    """«Повторить»: форма услуги с полями прошлой заявки, сотрудник проверяет и отправляет."""

    service: ServiceDetail
    fields: dict[str, Any]
    repeat_of_id: int


class TicketReply(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    attachment_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)


class TicketRatingIn(BaseModel):
    rating: int = Field(..., ge=1, le=5, description="Оценка от 1 до 5")
