"""Администрирование (ПТ-3): каталог - portal_admin, словарь синонимов и разбор свободных заявок - first_line,
отчёты (ФТ-11, ПТ-7) - portal_admin и first_line. Все изменения пишутся в audit_log."""

from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.api.deps import require_roles
from portal.db import get_session
from portal.models import AuditLog, Category, Service, Synonym, Ticket
from portal.schemas.common import ApiModel, OkResponse, Page
from portal.search import holder
from portal.search.text import normalize
from portal.services import reports
from portal.services.profile import CurrentUser
from portal.services.tickets import to_short

router = APIRouter(prefix="/admin", tags=["Администрирование"])

catalog_admin = require_roles("portal_admin")
dictionary_admin = require_roles("portal_admin", "first_line")


async def audit(
    session: AsyncSession, user: CurrentUser, action: str, entity: str, entity_id: Any, data: dict[str, Any]
) -> None:
    session.add(
        AuditLog(
            actor_id=user.id, action=action, entity=entity, entity_id=str(entity_id), data=jsonable(data)
        )
    )


def jsonable(data: dict[str, Any]) -> dict[str, Any]:
    return {k: (v.isoformat() if isinstance(v, date | datetime) else v) for k, v in data.items()}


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


@router.get("/categories", response_model=list[CategoryAdminOut])
async def list_categories(
    user: CurrentUser = Depends(catalog_admin), session: AsyncSession = Depends(get_session)
):
    return (await session.scalars(select(Category).order_by(Category.sort_order, Category.id))).all()


@router.post("/categories", response_model=CategoryAdminOut, status_code=201)
async def create_category(
    body: CategoryIn, user: CurrentUser = Depends(catalog_admin), session: AsyncSession = Depends(get_session)
):
    if await session.scalar(select(Category.id).where(Category.code == body.code)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Категория с таким кодом уже есть")
    row = Category(**body.model_dump())
    session.add(row)
    await session.flush()
    await audit(session, user, "create", "category", row.id, body.model_dump())
    await session.commit()
    return row


@router.patch("/categories/{category_id}", response_model=CategoryAdminOut)
async def patch_category(
    category_id: int,
    body: CategoryPatch,
    user: CurrentUser = Depends(catalog_admin),
    session: AsyncSession = Depends(get_session),
):
    row = await session.get(Category, category_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Категория не найдена")
    changes = body.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(row, key, value)
    await audit(session, user, "update", "category", row.id, changes)
    await session.commit()
    return row


@router.delete("/categories/{category_id}", response_model=OkResponse)
async def delete_category(
    category_id: int, user: CurrentUser = Depends(catalog_admin), session: AsyncSession = Depends(get_session)
):
    row = await session.get(Category, category_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Категория не найдена")
    if await session.scalar(select(func.count()).where(Service.category_id == category_id)):
        raise HTTPException(status.HTTP_409_CONFLICT, "В категории есть услуги: сначала перенесите их")
    await session.delete(row)
    await audit(session, user, "delete", "category", category_id, {"code": row.code})
    await session.commit()
    return OkResponse()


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


def _check_form(schema: dict[str, Any]) -> None:
    fields = schema.get("fields")
    if not isinstance(fields, list):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "form_schema.fields должен быть списком")
    names = set()
    for f in fields:
        if not isinstance(f, dict) or not f.get("name") or not f.get("type"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "У каждого поля нужны name и type")
        if f["name"] in names:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Поле {f['name']} повторяется")
        names.add(f["name"])


@router.get("/services", response_model=Page[ServiceAdminOut])
async def list_services(
    category_id: int | None = None,
    q: str | None = Query(None, max_length=200),
    include_inactive: bool = True,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(catalog_admin),
    session: AsyncSession = Depends(get_session),
):
    query = select(Service)
    if category_id:
        query = query.where(Service.category_id == category_id)
    if not include_inactive:
        query = query.where(Service.is_active.is_(True))
    if q:
        # Похожие названия через pg_trgm: опечатки в запросе администратора тоже находятся
        query = query.where(func.similarity(Service.name, q) > 0.2).order_by(
            func.similarity(Service.name, q).desc()
        )
    else:
        query = query.order_by(Service.category_id, Service.name)
    total = await session.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    rows = (await session.scalars(query.limit(limit).offset(offset))).all()
    return Page[ServiceAdminOut](
        items=[ServiceAdminOut.model_validate(r) for r in rows], total=total, limit=limit, offset=offset
    )


@router.post("/services", response_model=ServiceAdminOut, status_code=201)
async def create_service(
    body: ServiceIn, user: CurrentUser = Depends(catalog_admin), session: AsyncSession = Depends(get_session)
):
    if await session.scalar(select(Service.id).where(Service.code == body.code)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Услуга с таким кодом уже есть")
    if await session.get(Category, body.category_id) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Категория не найдена")
    _check_form(body.form_schema)
    row = Service(**body.model_dump())
    session.add(row)
    await session.flush()
    await audit(session, user, "create", "service", row.id, {"code": body.code, "name": body.name})
    await session.commit()
    holder.invalidate()
    return ServiceAdminOut.model_validate(row)


@router.patch("/services/{service_id}", response_model=ServiceAdminOut)
async def patch_service(
    service_id: int,
    body: ServicePatch,
    user: CurrentUser = Depends(catalog_admin),
    session: AsyncSession = Depends(get_session),
):
    row = await session.get(Service, service_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Услуга не найдена")
    changes = body.model_dump(exclude_unset=True)
    if "category_id" in changes and await session.get(Category, changes["category_id"]) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Категория не найдена")
    if "form_schema" in changes:
        _check_form(changes["form_schema"])
    for key, value in changes.items():
        setattr(row, key, value)
    await audit(session, user, "update", "service", row.id, changes)
    await session.commit()
    holder.invalidate()
    row = await session.get(Service, service_id, populate_existing=True)
    return ServiceAdminOut.model_validate(row)


@router.delete(
    "/services/{service_id}",
    response_model=OkResponse,
    summary="Снять услугу с публикации (история заявок сохраняется)",
)
async def deactivate_service(
    service_id: int, user: CurrentUser = Depends(catalog_admin), session: AsyncSession = Depends(get_session)
):
    row = await session.get(Service, service_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Услуга не найдена")
    row.is_active = False
    await audit(session, user, "deactivate", "service", row.id, {"code": row.code})
    await session.commit()
    holder.invalidate()
    return OkResponse()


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


async def _validate_synonym(
    session: AsyncSession,
    service_id: int | None,
    needs_clarification: bool,
    options: list[ClarificationOptionIn],
) -> None:
    if needs_clarification and len(options) < 2:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Для уточнения нужно минимум 2 варианта")
    if not needs_clarification and service_id is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Укажите услугу для синонима")
    ids = {service_id} | {o.service_id for o in options}
    ids.discard(None)
    if ids:
        found = set((await session.scalars(select(Service.id).where(Service.id.in_(ids)))).all())
        if found != ids:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Услуга не найдена")


@router.get("/synonyms", response_model=list[SynonymOut])
async def list_synonyms(
    service_id: int | None = None,
    user: CurrentUser = Depends(dictionary_admin),
    session: AsyncSession = Depends(get_session),
):
    query = select(Synonym).order_by(Synonym.term)
    if service_id:
        query = query.where(Synonym.service_id == service_id)
    return (await session.scalars(query)).all()


@router.post("/synonyms", response_model=SynonymOut, status_code=201)
async def create_synonym(
    body: SynonymIn,
    user: CurrentUser = Depends(dictionary_admin),
    session: AsyncSession = Depends(get_session),
):
    await _validate_synonym(session, body.service_id, body.needs_clarification, body.clarification_options)
    term = normalize(body.term)
    if not term:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Пустой синоним")
    duplicate = await session.scalar(
        select(Synonym.id).where(
            Synonym.term == term, Synonym.service_id.is_not_distinct_from(body.service_id)
        )
    )
    if duplicate:
        raise HTTPException(status.HTTP_409_CONFLICT, "Такой синоним уже есть")
    row = Synonym(
        term=term,
        service_id=body.service_id,
        needs_clarification=body.needs_clarification,
        clarification_options=[o.model_dump() for o in body.clarification_options],
    )
    session.add(row)
    await session.flush()
    await audit(session, user, "create", "synonym", row.id, {"term": term, "service_id": body.service_id})
    await session.commit()
    holder.invalidate()
    return row


@router.patch("/synonyms/{synonym_id}", response_model=SynonymOut)
async def patch_synonym(
    synonym_id: int,
    body: SynonymPatch,
    user: CurrentUser = Depends(dictionary_admin),
    session: AsyncSession = Depends(get_session),
):
    row = await session.get(Synonym, synonym_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Синоним не найден")
    changes = body.model_dump(exclude_unset=True)
    service_id = changes.get("service_id", row.service_id)
    needs = changes.get("needs_clarification", row.needs_clarification)
    options = (
        body.clarification_options
        if body.clarification_options is not None
        else [ClarificationOptionIn(**o) for o in row.clarification_options]
    )
    await _validate_synonym(session, service_id, needs, options)
    if "term" in changes:
        row.term = normalize(changes["term"])
    row.service_id = service_id
    row.needs_clarification = needs
    row.clarification_options = [o.model_dump() for o in options]
    await audit(session, user, "update", "synonym", row.id, changes)
    await session.commit()
    holder.invalidate()
    return row


@router.delete("/synonyms/{synonym_id}", response_model=OkResponse)
async def delete_synonym(
    synonym_id: int,
    user: CurrentUser = Depends(dictionary_admin),
    session: AsyncSession = Depends(get_session),
):
    row = await session.get(Synonym, synonym_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Синоним не найден")
    await session.delete(row)
    await audit(session, user, "delete", "synonym", synonym_id, {"term": row.term})
    await session.commit()
    holder.invalidate()
    return OkResponse()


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


@router.get(
    "/free-form-tickets",
    response_model=Page[FreeFormAdminOut],
    summary="Заявки своими словами для разбора 1-й линией",
)
async def free_form_tickets(
    unreviewed: bool = True,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(dictionary_admin),
    session: AsyncSession = Depends(get_session),
):
    query = select(Ticket).where(Ticket.is_free_form.is_(True))
    if unreviewed:
        query = query.where(Ticket.final_category_id.is_(None))
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (await session.scalars(query.order_by(Ticket.created_at.desc()).limit(limit).offset(offset))).all()
    items = [
        FreeFormAdminOut(
            ticket=to_short(t).model_dump(mode="json"),
            employee_id=t.employee_id,
            query_text=t.query_text,
            description=t.description,
            suggested_category_id=t.suggested_category_id,
            category_id=t.category_id,
            final_category_id=t.final_category_id,
        )
        for t in rows
    ]
    return Page[FreeFormAdminOut](items=items, total=total, limit=limit, offset=offset)


@router.post(
    "/tickets/{ticket_id}/reclassify",
    response_model=OkResponse,
    summary="Категория после разбора 1-й линией (метрика переклассификации, ПТ-7)",
)
async def reclassify(
    ticket_id: int,
    body: ReclassifyIn,
    user: CurrentUser = Depends(dictionary_admin),
    session: AsyncSession = Depends(get_session),
):
    ticket = await session.get(Ticket, ticket_id)
    if ticket is None or not ticket.is_free_form:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Свободная заявка не найдена")
    if await session.get(Category, body.category_id) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Категория не найдена")
    ticket.final_category_id = body.category_id
    await audit(
        session, user, "reclassify", "ticket", ticket.id, {"from": ticket.category_id, "to": body.category_id}
    )
    await session.commit()
    return OkResponse()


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


reports_router = APIRouter(prefix="/reports", tags=["Отчёты"])


@reports_router.get(
    "/empty-searches",
    response_model=list[EmptySearchRow],
    summary="Запросы с пустой выдачей - для пополнения словаря синонимов (ФТ-11)",
)
async def empty_searches(
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = Query(100, ge=1, le=1000),
    user: CurrentUser = Depends(dictionary_admin),
    session: AsyncSession = Depends(get_session),
):
    return await reports.empty_searches(session, date_from, date_to, limit)


@reports_router.get(
    "/pilot",
    response_model=PilotMetrics,
    summary="Метрики пилота за период: пустые выдачи, поиск -> заявка, переклассификация, бот",
)
async def pilot(
    date_from: date | None = None,
    date_to: date | None = None,
    user: CurrentUser = Depends(dictionary_admin),
    session: AsyncSession = Depends(get_session),
):
    return await reports.pilot_metrics(session, date_from, date_to)
