"""Версия 3: кофе-встречи с коллегами из других подразделений."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from portal.clock import utcnow
from portal.models.base import Base

COFFEE_STATUSES = {
    "proposed": "Пара найдена",
    "scheduled": "Время согласовано",
    "done": "Встреча состоялась",
    "skipped": "Пропущена",
    "expired": "Не состоялась",
}
ACTIVE_PAIR_STATUSES = ("proposed", "scheduled")


class CoffeeProfile(Base):
    __tablename__ = "coffee_profile"

    employee_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=False)
    # biweekly - раз в 2 недели, monthly - раз в месяц
    frequency: Mapped[str] = mapped_column(String(16), default="monthly")
    # onsite - на площадке, online - онлайн
    format: Mapped[str] = mapped_column(String(16), default="online")
    interests: Mapped[list[Any]] = mapped_column(default=list)
    paused_until: Mapped[date | None]
    # all - участие видно в профиле всем, nobody - никому
    visibility: Mapped[str] = mapped_column(String(16), default="all")
    # portal или email
    channel: Mapped[str] = mapped_column(String(16), default="portal")
    # Не получил пару в прошлый раз - получит первым
    priority: Mapped[bool] = mapped_column(default=False)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow, onupdate=utcnow)


class CoffeePair(Base):
    __tablename__ = "coffee_pair"
    __table_args__ = (
        Index("ix_coffee_pair_a", "employee_a", "created_at"),
        Index("ix_coffee_pair_b", "employee_b", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    period: Mapped[str] = mapped_column(String(16))
    employee_a: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"))
    employee_b: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(16), default="proposed", index=True)
    format: Mapped[str] = mapped_column(String(16))
    meeting_at: Mapped[datetime | None]
    proposed_by: Mapped[int | None] = mapped_column(ForeignKey("employee.id", ondelete="SET NULL"))
    met_a: Mapped[bool | None]
    met_b: Mapped[bool | None]
    # Когда участникам ушёл вопрос «Встреча состоялась?»; новое время встречи сбрасывает
    met_asked_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow, onupdate=utcnow)

    def partner_of(self, employee_id: int) -> int:
        return self.employee_b if self.employee_a == employee_id else self.employee_a

    def has(self, employee_id: int) -> bool:
        return employee_id in (self.employee_a, self.employee_b)


class CoffeeMessage(Base):
    __tablename__ = "coffee_message"

    id: Mapped[int] = mapped_column(primary_key=True)
    pair_id: Mapped[int] = mapped_column(ForeignKey("coffee_pair.id", ondelete="CASCADE"), index=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)


class CoffeeComplaint(Base):
    __tablename__ = "coffee_complaint"

    id: Mapped[int] = mapped_column(primary_key=True)
    pair_id: Mapped[int] = mapped_column(ForeignKey("coffee_pair.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)
