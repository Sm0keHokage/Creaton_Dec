"""Версия 2: признание - благодарности, гранулы, мерч, лидеры квартала и года."""

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from portal.clock import utcnow
from portal.models.base import Base

THANKS_STATUSES = {
    "pending": "На согласовании",
    "returned": "Возвращена на уточнение",
    "rejected": "Отклонена",
    "approved": "Согласована",
    "released": "Выдана по итогам квартала",
}

MERCH_STATUSES = {
    "placed": "Оформлен",
    "ready": "Готов к выдаче",
    "issued": "Выдан",
    "cancelled": "Отменён",
}


class Thanks(Base):
    __tablename__ = "thanks"
    __table_args__ = (
        Index("ix_thanks_sender_quarter", "sender_id", "quarter"),
        Index("ix_thanks_recipient_quarter", "recipient_id", "quarter"),
        Index("ix_thanks_text_trgm", "text", postgresql_using="gin", postgresql_ops={"text": "gin_trgm_ops"}),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"))
    recipient_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"))
    reason: Mapped[str] = mapped_column(String(32))
    text: Mapped[str] = mapped_column(Text)
    # profile - из профиля коллеги, ticket - из закрытой заявки, coffee - после кофе-встречи
    source: Mapped[str] = mapped_column(String(16), default="profile")
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("ticket.id", ondelete="SET NULL"))
    coffee_pair_id: Mapped[int | None] = mapped_column(ForeignKey("coffee_pair.id", ondelete="SET NULL"))
    quarter: Mapped[str] = mapped_column(String(8), index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    # Отметки подозрительности: [{"code": "mutual", "label": "..."}]
    flags: Mapped[list[Any]] = mapped_column(default=list)
    hr_comment: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("employee.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None]
    released_at: Mapped[datetime | None]
    # Вклад не описан, запрос уточнения руководителем, не учитывать при выборе лидеров
    contribution_missing: Mapped[bool] = mapped_column(default=False)
    clarification_requested: Mapped[bool] = mapped_column(default=False)
    excluded_from_leaders: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow, onupdate=utcnow)


class GrainLedger(Base):
    """Журнал гранул. Баланс = сумма amount: он всегда сходится с историей."""

    __tablename__ = "grain_ledger"
    __table_args__ = (
        # Повторное закрытие квартала не начисляет гранулы за ту же благодарность второй раз
        Index("uq_grain_ledger_thanks", "ref_id", unique=True, postgresql_where=text("kind = 'thanks'")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"), index=True)
    amount: Mapped[int]
    # thanks - за благодарность, manual - ручное начисление, merch - заказ, refund - возврат за отмену
    kind: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(255))
    comment: Mapped[str | None] = mapped_column(Text)
    ref_id: Mapped[int | None]
    author_id: Mapped[int | None] = mapped_column(ForeignKey("employee.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)


class MerchItem(Base):
    __tablename__ = "merch_item"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    price: Mapped[int]
    sizes: Mapped[list[Any]] = mapped_column(default=list)
    stock: Mapped[int] = mapped_column(default=0)
    image_url: Mapped[str | None] = mapped_column(String(512))
    is_active: Mapped[bool] = mapped_column(default=True)


class MerchOrder(Base):
    __tablename__ = "merch_order"

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("merch_item.id", ondelete="RESTRICT"))
    size: Mapped[str | None] = mapped_column(String(16))
    site: Mapped[str] = mapped_column(String(128))
    price: Mapped[int]
    status: Mapped[str] = mapped_column(String(16), default="placed", index=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow, onupdate=utcnow)


class LeaderNomination(Base):
    """Выбор лидеров: квартал - руководитель предлагает, вышестоящий утверждает."""

    __tablename__ = "leader_nomination"

    id: Mapped[int] = mapped_column(primary_key=True)
    quarter: Mapped[str] = mapped_column(String(8), index=True)
    manager_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"))
    justification: Mapped[str] = mapped_column(Text)
    # sent - на утверждении, approved - утверждён, returned - возвращён руководителю
    status: Mapped[str] = mapped_column(String(16), default="sent")
    approver_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"), index=True)
    comment: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)


class LeaderStatus(Base):
    """Статус «Лидер квартала» (period 2026-Q4) или «Лидер года» (period 2026)."""

    __tablename__ = "leader_status"
    __table_args__ = (UniqueConstraint("employee_id", "kind", "period"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(8))
    period: Mapped[str] = mapped_column(String(8))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("employee.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)
