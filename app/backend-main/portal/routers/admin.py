"""Администрирование: каталог - portal_admin, словарь синонимов и разбор свободных заявок - first_line,
отчёты - portal_admin и first_line. Все изменения пишутся в audit_log."""

from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.db import get_session
from portal.dependencies import require_roles
from portal.domain.user import CurrentUser
from portal.models import AuditLog, Category, Employee, Service, Synonym, Ticket
from portal.schemas.admin import (
    CardSynonymsIn,
    CategoryAdminOut,
    CategoryIn,
    CategoryPatch,
    ClarificationOptionIn,
    CorrectionRow,
    EmptySearchRow,
    FormFieldIn,
    FreeFormAdminOut,
    PilotMetrics,
    ReclassifyIn,
    ServiceAdminOut,
    ServiceIn,
    ServicePatch,
    SynonymIn,
    SynonymOut,
    SynonymPatch,
)
from portal.schemas.common import OkResponse, Page
from portal.search import holder
from portal.search.text import normalize
from portal.seed.catalog_structure import BUSINESS_UNITS, PROFILE_FIELDS
from portal.services import reports
from portal.services.tickets import to_short

router = APIRouter(prefix="/admin", tags=["Администрирование"])

catalog_admin = require_roles("portal_admin")
dictionary_admin = require_roles("portal_admin", "first_line")
# ИИ-21: услуга без 3 примеров формулировок не публикуется - по ним её находят поиск и Помощник
MIN_EXAMPLES = 3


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


def _reject_nulls(changes: dict[str, Any], nullable: set[str]) -> None:
    """В PATCH null допустим только для необязательных полей, иначе запись упадёт в БД."""
    for key, value in changes.items():
        if value is None and key not in nullable:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Поле {key} не может быть пустым")


# --- категории ---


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
    _reject_nulls(changes, {"description", "icon"})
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


def _form_error(index: int, raw: Any, exc: ValidationError) -> str:
    problems = []
    for err in exc.errors():
        if err["type"] == "value_error":
            problems.append(str(err["ctx"]["error"]))
        else:
            where = ".".join(str(p) for p in err["loc"])
            problems.append(f"{where}: {err['msg']}" if where else err["msg"])
    name = raw.get("name") if isinstance(raw, dict) else None
    return f"Поле формы №{index + 1}{f' ({name})' if name else ''}: {'; '.join(problems)}"


def _checked_form(schema: Any, external_url: str | None) -> dict[str, Any]:
    """Проверка form_schema. В форму услуги без внешней ссылки добавляются недостающие поля профиля:
    ФИО, телефон, подразделение и бизнес-единица уходят в заявку сами (ФТ-26)."""
    fields = schema.get("fields") if isinstance(schema, dict) else None
    if not isinstance(fields, list):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "form_schema.fields должен быть списком")
    names = set()
    for index, f in enumerate(fields):
        try:
            FormFieldIn.model_validate(f)
        except ValidationError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, _form_error(index, f, exc)) from exc
        if f["name"] in names:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Поле {f['name']} повторяется")
        names.add(f["name"])
    if external_url:
        return schema
    missing = [dict(f) for f in PROFILE_FIELDS if f["name"] not in names]
    return {**schema, "fields": missing + fields}


async def _checked_units(session: AsyncSession, units: list[str] | None) -> list[str] | None:
    """Пустой список - услуга для всех. Опечатка в коде сделала бы услугу недоступной всем сотрудникам."""
    if not units:
        return None
    in_org = (await session.scalars(select(Employee.business_unit).distinct())).all()
    known = set(BUSINESS_UNITS) | set(in_org)
    unknown = [u for u in units if u not in known]
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, f"Неизвестная бизнес-единица: {', '.join(unknown)}"
        )
    return list(dict.fromkeys(units))


def _check_examples(examples: list[str]) -> None:
    if len({e.strip().casefold() for e in examples if e.strip()}) < MIN_EXAMPLES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Добавьте не меньше {MIN_EXAMPLES} разных примеров формулировок: без них услуга не публикуется",
        )


async def _check_name(session: AsyncSession, name: str, service_id: int | None = None) -> None:
    """Каждая услуга в каталоге один раз (ФТ-13): среди опубликованных названия не повторяются."""
    # Сравнение в Python: lower() в PostgreSQL зависит от локали базы и может не знать кириллицу
    rows = (await session.execute(select(Service.id, Service.name).where(Service.is_active.is_(True)))).all()
    wanted = name.strip().casefold()
    if any(sid != service_id and other.strip().casefold() == wanted for sid, other in rows):
        raise HTTPException(status.HTTP_409_CONFLICT, "Услуга с таким названием уже есть в каталоге")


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
    if body.is_active:
        await _check_name(session, body.name)
        _check_examples(body.examples)
    data = body.model_dump()
    data["form_schema"] = _checked_form(body.form_schema, body.external_url)
    data["business_units"] = await _checked_units(session, body.business_units)
    row = Service(**data)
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
    _reject_nulls(changes, {"description", "business_units", "external_url", "itilium_service_code"})
    if "category_id" in changes and await session.get(Category, changes["category_id"]) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Категория не найдена")
    if changes.get("is_active", row.is_active) and ("name" in changes or not row.is_active):
        await _check_name(session, changes.get("name", row.name), row.id)
    if changes.get("is_active", row.is_active) and ("examples" in changes or not row.is_active):
        _check_examples(changes.get("examples", row.examples or []))
    external_url = changes.get("external_url", row.external_url)
    if "form_schema" in changes or ("external_url" in changes and not external_url):
        # Внешнюю ссылку убрали - форма становится обычной и получает поля профиля
        schema = changes.get("form_schema", row.form_schema or {"fields": []})
        changes["form_schema"] = _checked_form(schema, external_url)
    if "business_units" in changes:
        changes["business_units"] = await _checked_units(session, changes["business_units"])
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


def _card_synonyms(service: Service) -> list[SynonymOut]:
    return [
        SynonymOut(id=None, term=term, service_id=service.id, source="card")
        for term in service.synonyms or []
    ]


async def _check_duplicate(
    session: AsyncSession, term: str, service_id: int | None, synonym_id: int | None = None
) -> None:
    query = select(Synonym.id).where(
        Synonym.term == term, Synonym.service_id.is_not_distinct_from(service_id)
    )
    if synonym_id is not None:
        query = query.where(Synonym.id != synonym_id)
    if await session.scalar(query.limit(1)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Такой синоним уже есть")
    service = await session.get(Service, service_id) if service_id is not None else None
    if service is not None and term in {normalize(s) for s in service.synonyms or []}:
        raise HTTPException(status.HTTP_409_CONFLICT, "Такой синоним уже есть в карточке услуги")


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


@router.get(
    "/synonyms",
    response_model=list[SynonymOut],
    summary="Словарь синонимов вместе со стартовыми синонимами из карточек услуг",
)
async def list_synonyms(
    service_id: int | None = None,
    user: CurrentUser = Depends(dictionary_admin),
    session: AsyncSession = Depends(get_session),
):
    query = select(Synonym)
    services = select(Service).where(Service.is_active.is_(True))
    if service_id:
        query = query.where(Synonym.service_id == service_id)
        services = select(Service).where(Service.id == service_id)
    items = [SynonymOut.model_validate(row) for row in (await session.scalars(query)).all()]
    for service in (await session.scalars(services)).all():
        items.extend(_card_synonyms(service))
    return sorted(items, key=lambda s: (s.term, s.source))


@router.put(
    "/services/{service_id}/synonyms",
    response_model=list[SynonymOut],
    summary="Стартовые синонимы в карточке услуги: правит 1-я линия",
)
async def put_card_synonyms(
    service_id: int,
    body: CardSynonymsIn,
    user: CurrentUser = Depends(dictionary_admin),
    session: AsyncSession = Depends(get_session),
):
    row = await session.get(Service, service_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Услуга не найдена")
    terms = list(dict.fromkeys(term for term in map(normalize, body.synonyms) if term))
    before = list(row.synonyms or [])
    await audit(session, user, "update", "service_synonyms", row.id, {"before": before, "after": terms})
    row.synonyms = terms
    await session.commit()
    holder.invalidate()
    return _card_synonyms(row)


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
    await _check_duplicate(session, term, body.service_id)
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
    _reject_nulls(changes, {"service_id", "clarification_options"})
    service_id = changes.get("service_id", row.service_id)
    needs = changes.get("needs_clarification", row.needs_clarification)
    options = (
        body.clarification_options
        if body.clarification_options is not None
        else [ClarificationOptionIn(**o) for o in row.clarification_options]
    )
    await _validate_synonym(session, service_id, needs, options)
    term = normalize(changes["term"]) if "term" in changes else row.term
    if not term:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Пустой синоним")
    if term != row.term or service_id != row.service_id:
        await _check_duplicate(session, term, service_id, row.id)
    row.term = term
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
    summary="Категория после разбора 1-й линией (метрика переклассификации)",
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


reports_router = APIRouter(prefix="/reports", tags=["Отчёты"])


@reports_router.get(
    "/empty-searches",
    response_model=list[EmptySearchRow],
    summary="Запросы с пустой выдачей - для пополнения словаря синонимов",
)
async def empty_searches(
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = Query(100, ge=1, le=1000),
    source: Literal["search", "autoreply", "bot", "all"] = Query(
        "search",
        description="search - поиск портала, autoreply - письма без найденной услуги, "
        "bot - запросы к Помощнику без найденных услуг, all - всё",
    ),
    user: CurrentUser = Depends(dictionary_admin),
    session: AsyncSession = Depends(get_session),
):
    return await reports.empty_searches(session, date_from, date_to, limit, source)


@reports_router.get(
    "/corrections",
    response_model=list[CorrectionRow],
    summary="Журнал исправлений: услугу сменил сотрудник или категорию - 1-я линия (ИИ-13, ИИ-22)",
)
async def corrections(
    date_from: date | None = None,
    date_to: date | None = None,
    service_id: int | None = Query(
        None, description="Предложенная или выбранная услуга; исправления 1-й линии тогда не показываются"
    ),
    category_id: int | None = Query(None, description="Категория до или после исправления"),
    limit: int = Query(200, ge=1, le=1000),
    user: CurrentUser = Depends(dictionary_admin),
    session: AsyncSession = Depends(get_session),
):
    return await reports.corrections(session, date_from, date_to, service_id, category_id, limit)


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
