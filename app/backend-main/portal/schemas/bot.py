from typing import Any

from pydantic import BaseModel, Field

from portal.schemas.catalog import CategoryShort, ServiceCard
from portal.schemas.common import ApiModel
from portal.schemas.tickets import TicketShort


class BotSource(ApiModel):
    type: str
    id: int | None = None
    title: str


class BotMessage(ApiModel):
    text: str
    source: BotSource | None = Field(None, description="Источник ответа из базы знаний")


class BotButton(ApiModel):
    label: str
    node_id: int | None = None
    action: str | None = Field(
        None,
        description="start | operator | free_form | confirm | edit | open_portal | helped | not_helped. "
        "Кнопка без action, node_id и url - вариант ответа на уточняющий вопрос: её label отправить "
        "в /bot/message как text вместе с draft",
    )
    service_id: int | None = None
    url: str | None = None


class DraftField(ApiModel):
    name: str
    label: str
    value: Any = None
    type: str = "text"
    required: bool = False
    options: list[str] | None = None


class TicketDraft(ApiModel):
    """Карточка «Создать заявку: услуга, поля»."""

    service: ServiceCard
    summary: str
    fields: list[DraftField]
    values: dict[str, Any]
    missing_fields: list[str] = []
    awaiting_field: str | None = None


class BotReply(ApiModel):
    messages: list[BotMessage]
    buttons: list[BotButton] = []
    draft: TicketDraft | None = None
    tickets: list[TicketShort] = []
    ticket: TicketShort | None = None
    feedback: bool = Field(False, description="Показать «Это помогло / Не помогло»")
    free_form_text: str | None = Field(None, description="Текст для заявки своими словами из диалога")
    suggested_category: CategoryShort | None = Field(
        None, description="Категория для заявки своими словами, которую предложил ассистент"
    )


class HistoryItem(BaseModel):
    role: str = Field(pattern="^(user|bot)$")
    text: str = Field(max_length=4000)


class DraftIn(BaseModel):
    service_id: int
    fields: dict[str, Any] = {}
    awaiting_field: str | None = None


class BotMessageIn(BaseModel):
    text: str | None = Field(None, max_length=2000)
    node_id: int | None = None
    history: list[HistoryItem] = Field([], max_length=50)
    draft: DraftIn | None = None


class BotConfirmIn(BaseModel):
    service_id: int
    fields: dict[str, Any] = {}


class BotFeedbackIn(BaseModel):
    helped: bool
    history: list[HistoryItem] = Field([], max_length=50)
    context: dict[str, Any] = {}


class BotDialogIn(BaseModel):
    history: list[HistoryItem] = Field([], max_length=50)
    text: str | None = Field(None, max_length=2000)
    suggested_category_id: int | None = Field(None, description="suggested_category.id из ответа Помощника")
