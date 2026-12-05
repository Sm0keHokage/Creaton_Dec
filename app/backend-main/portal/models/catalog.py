from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from portal.clock import utcnow
from portal.models.base import Base

SERVICE_TYPES = {
    "broken": "Что-то сломалось",
    "new": "Нужно новое",
    "access": "Нужен доступ",
    "info": "Справка",
}


class Category(Base):
    __tablename__ = "category"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    icon: Mapped[str | None] = mapped_column(String(64))
    sort_order: Mapped[int] = mapped_column(default=100)


class Service(Base):
    __tablename__ = "service"
    __table_args__ = (
        Index(
            "ix_service_name_trgm", "name", postgresql_using="gin", postgresql_ops={"name": "gin_trgm_ops"}
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("category.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    type: Mapped[str] = mapped_column(String(16))
    sla_days: Mapped[int] = mapped_column(default=3)
    synonyms: Mapped[list[Any]] = mapped_column(default=list)
    keywords: Mapped[list[Any]] = mapped_column(default=list)
    examples: Mapped[list[Any]] = mapped_column(default=list)
    form_schema: Mapped[dict[str, Any]] = mapped_column(default=dict)
    is_finance: Mapped[bool] = mapped_column(default=False)
    # None - услуга для всех бизнес-единиц, иначе список кодов бизнес-единиц
    business_units: Mapped[list[Any] | None]
    external_url: Mapped[str | None] = mapped_column(String(512))
    itilium_service_code: Mapped[str | None] = mapped_column(String(128))
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow, onupdate=utcnow)

    category: Mapped[Category] = relationship(lazy="joined")


class ServiceLegacyMap(Base):
    """Старые темы обращений (каталог 2025, классификация новой бизнес-единицы) -> новая услуга."""

    __tablename__ = "service_legacy_map"
    __table_args__ = (UniqueConstraint("source", "old_service_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(32), default="catalog_2025")
    old_service_code: Mapped[str] = mapped_column(String(512))
    service_id: Mapped[int] = mapped_column(ForeignKey("service.id", ondelete="CASCADE"), index=True)
    requests_year: Mapped[int] = mapped_column(default=0)


class ServiceStats(Base):
    """Обращения за год и популярность. department_id = NULL - по всей компании."""

    __tablename__ = "service_stats"
    __table_args__ = (
        Index(
            "uq_service_stats_company",
            "service_id",
            unique=True,
            postgresql_where=text("department_id IS NULL"),
        ),
        Index(
            "uq_service_stats_department",
            "service_id",
            "department_id",
            unique=True,
            postgresql_where=text("department_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("service.id", ondelete="CASCADE"))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("department.id", ondelete="CASCADE"))
    # Обращения из выгрузки (база до запуска портала) и итог за год с заявками портала
    imported_requests: Mapped[int] = mapped_column(default=0)
    requests_year: Mapped[int] = mapped_column(default=0)
    popularity: Mapped[float] = mapped_column(default=0.0)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow, onupdate=utcnow)


class Synonym(Base):
    """Словарь синонимов. Неоднозначное слово: needs_clarification и варианты-уточнения."""

    __tablename__ = "synonym"
    __table_args__ = (UniqueConstraint("term", "service_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    term: Mapped[str] = mapped_column(String(255), index=True)
    service_id: Mapped[int | None] = mapped_column(ForeignKey("service.id", ondelete="CASCADE"))
    needs_clarification: Mapped[bool] = mapped_column(default=False)
    # [{"label": "Автомобиль", "service_id": 12, "query": "заказ авто"}]
    clarification_options: Mapped[list[Any]] = mapped_column(default=list)
