import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from portal.clock import utcnow
from portal.models.base import Base
from portal.models.catalog import Category, Service

# Статусы заявок Итилиума (дерево чат-бота, «Статусы обращений»)
STATUS_LABELS = {
    "queued": "В очереди",
    "assigned": "Назначено",
    "in_progress": "В работе",
    "approval": "Согласование",
    "data_request": "Запрос данных",
    "review": "На проверке",
    "done": "Выполнено",
    "closed": "Закрыто",
    "cancelled": "Аннулировано",
}
WAITING_STATUSES = {"data_request", "review"}
FINAL_STATUSES = {"done", "closed", "cancelled"}


class Ticket(Base):
    """Локальная копия заявок, поданных через портал."""

    __tablename__ = "ticket"
    __table_args__ = (Index("ix_ticket_employee_created", "employee_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    itilium_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    number: Mapped[str | None] = mapped_column(String(32), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"))
    service_id: Mapped[int | None] = mapped_column(ForeignKey("service.id", ondelete="SET NULL"), index=True)
    # Категория, которую предложила система для свободной формы, и выбранная сотрудником
    suggested_category_id: Mapped[int | None] = mapped_column(ForeignKey("category.id", ondelete="SET NULL"))
    category_id: Mapped[int | None] = mapped_column(ForeignKey("category.id", ondelete="SET NULL"))
    # Категория после разбора 1-й линией: для доли переклассифицированных заявок
    final_category_id: Mapped[int | None] = mapped_column(ForeignKey("category.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(32), default="queued")
    fields: Mapped[dict[str, Any]] = mapped_column(default=dict)
    query_text: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    urgency: Mapped[str] = mapped_column(String(16), default="normal")
    is_free_form: Mapped[bool] = mapped_column(default=False)
    source: Mapped[str] = mapped_column(String(32), default="portal")
    search_log_id: Mapped[int | None] = mapped_column(ForeignKey("search_log.id", ondelete="SET NULL"))
    repeat_of_id: Mapped[int | None] = mapped_column(ForeignKey("ticket.id", ondelete="SET NULL"))
    executor_id: Mapped[int | None] = mapped_column(ForeignKey("employee.id", ondelete="SET NULL"))
    executor_name: Mapped[str | None] = mapped_column(String(255))
    due_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow, onupdate=utcnow)
    closed_at: Mapped[datetime | None]
    rating: Mapped[int | None]

    service: Mapped[Service | None] = relationship(lazy="joined")
    category: Mapped[Category | None] = relationship(lazy="joined", foreign_keys=[category_id])


class TicketStatusHistory(Base):
    __tablename__ = "ticket_status_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("ticket.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(32))
    comment: Mapped[str | None] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)


class Attachment(Base):
    """Вложение хранится на диске до передачи в Итилиум."""

    __tablename__ = "attachment"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"), index=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("ticket.id", ondelete="SET NULL"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(128))
    size: Mapped[int] = mapped_column(BigInteger)
    storage_path: Mapped[str] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)


class Favorite(Base):
    __tablename__ = "favorite"

    employee_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"), primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("service.id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)


class SearchLog(Base):
    __tablename__ = "search_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int | None] = mapped_column(
        ForeignKey("employee.id", ondelete="SET NULL"), index=True
    )
    query: Mapped[str] = mapped_column(Text)
    normalized_query: Mapped[str] = mapped_column(Text)
    # search - выдача, autoreply - автоответ на письмо, bot - Помощник (журнал ассистента, ИИ-13)
    source: Mapped[str] = mapped_column(String(16), default="search")
    results: Mapped[list[Any]] = mapped_column(default=list)
    chosen_service_id: Mapped[int | None] = mapped_column(ForeignKey("service.id", ondelete="SET NULL"))
    is_empty: Mapped[bool] = mapped_column(default=False)
    used_fallback: Mapped[bool] = mapped_column(default=False)
    ended_with_ticket: Mapped[bool] = mapped_column(default=False)
    # Помощник: kind, picked_service_id - выбор ассистента, mode, provider, model, latency_ms, fallback
    details: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow, index=True)


class BotNode(Base):
    """Дерево Помощника, не больше 2 уровней."""

    __tablename__ = "bot_node"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("bot_node.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(255))
    answer: Mapped[str | None] = mapped_column(Text)
    # [{"type": "service", "service_code": "ndfl"}, {"type": "link", "label": "...", "url": "..."}, ...]
    actions: Mapped[list[Any]] = mapped_column(default=list)
    keywords: Mapped[list[Any]] = mapped_column(default=list)
    is_quick: Mapped[bool] = mapped_column(default=False)
    sort_order: Mapped[int] = mapped_column(default=100)


class BotEvent(Base):
    __tablename__ = "bot_event"

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int | None] = mapped_column(
        ForeignKey("employee.id", ondelete="SET NULL"), index=True
    )
    # open, button, message, helped, not_helped, operator, ticket
    type: Mapped[str] = mapped_column(String(32), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow, index=True)


class Notification(Base):
    __tablename__ = "notification"
    __table_args__ = (Index("ix_notification_employee_created", "employee_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(255))
    body: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    is_read: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)


class PushSubscription(Base):
    __tablename__ = "push_subscription"

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"), index=True)
    endpoint: Mapped[str] = mapped_column(Text, unique=True)
    p256dh: Mapped[str] = mapped_column(String(255))
    auth: Mapped[str] = mapped_column(String(255))
    user_agent: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)


class News(Base):
    """Новости на главной: site = NULL - общие, иначе только для площадки."""

    __tablename__ = "news"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    site: Mapped[str | None] = mapped_column(String(128))
    url: Mapped[str | None] = mapped_column(String(512))
    published_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("employee.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(64))
    entity: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)


class ItiliumStubTicket(Base):
    """Хранилище заглушки Итилиума: имитирует внешнюю систему до подключения API."""

    __tablename__ = "itilium_stub_ticket"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(32), unique=True)
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    status: Mapped[str] = mapped_column(String(32), default="queued")
    executor_login: Mapped[str | None] = mapped_column(String(128))
    executor_name: Mapped[str | None] = mapped_column(String(255))
    category_code: Mapped[str | None] = mapped_column(String(64))
    comments: Mapped[list[Any]] = mapped_column(default=list)
    auto_progress: Mapped[bool] = mapped_column(default=True)
    due_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow, index=True)
