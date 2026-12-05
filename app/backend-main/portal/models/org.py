from datetime import date, datetime
from typing import Any

from sqlalchemy import ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from portal.clock import utcnow
from portal.models.base import Base

ROLES = ("hr_admin", "merch_admin", "first_line", "portal_admin")


class Department(Base):
    __tablename__ = "department"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("department.id", ondelete="SET NULL"))
    business_unit: Mapped[str] = mapped_column(String(64))
    is_finance_function: Mapped[bool] = mapped_column(default=False)


class Employee(Base):
    __tablename__ = "employee"

    id: Mapped[int] = mapped_column(primary_key=True)
    ad_login: Mapped[str] = mapped_column(String(128), unique=True)
    fio: Mapped[str] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(64))
    position: Mapped[str | None] = mapped_column(String(255))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("department.id", ondelete="SET NULL"))
    manager_id: Mapped[int | None] = mapped_column(ForeignKey("employee.id", ondelete="SET NULL"))
    business_unit: Mapped[str] = mapped_column(String(64))
    site: Mapped[str | None] = mapped_column(String(128))
    hire_date: Mapped[date | None]
    is_active: Mapped[bool] = mapped_column(default=True)

    department: Mapped[Department | None] = relationship(lazy="joined")


class RoleAssignment(Base):
    __tablename__ = "role_assignment"

    employee_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(32), primary_key=True)


class UserSettings(Base):
    __tablename__ = "user_settings"

    employee_id: Mapped[int] = mapped_column(ForeignKey("employee.id", ondelete="CASCADE"), primary_key=True)
    hide_from_feed: Mapped[bool] = mapped_column(default=False)
    onboarding_done: Mapped[bool] = mapped_column(default=False)
    hidden_cards: Mapped[list[Any]] = mapped_column(default=list)
    notification_prefs: Mapped[dict[str, Any]] = mapped_column(default=dict)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow, onupdate=utcnow)
