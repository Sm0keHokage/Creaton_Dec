"""Вызовы от других систем по внутреннему ключу X-Internal-Key."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.db import get_session
from portal.dependencies import require_internal_key
from portal.models import BotNode, Service
from portal.schemas.internal import (
    AutoreplyMailOut,
    AutoreplyOut,
    IncomingMailIn,
    KbArticleForRag,
    RagExport,
    ServiceCardForRag,
)
from portal.search.holder import service_synonyms, synonyms_by_service
from portal.services.autoreply import autoreply_link, autoreply_mail
from portal.services.catalog import sla_label
from portal.services.forms import resolve_default

router = APIRouter(tags=["Внутренние вызовы"], dependencies=[Depends(require_internal_key)])


@router.get(
    "/autoreply/link",
    response_model=AutoreplyOut,
    summary="Ссылка на услугу для автоответа на письмо в поддержку (вариант A)",
)
async def autoreply(
    text: str = Query(..., min_length=1, max_length=10000), session: AsyncSession = Depends(get_session)
):
    return await autoreply_link(session, text)


@router.post(
    "/internal/autoreply/mail",
    response_model=AutoreplyMailOut,
    summary="Автоответ на письмо в поддержку из портала (вариант B): подбор услуги и ответ по почте",
)
async def autoreply_by_mail(body: IncomingMailIn, session: AsyncSession = Depends(get_session)):
    return await autoreply_mail(session, body.sender, body.subject, body.text)


@router.get(
    "/internal/rag/export",
    response_model=RagExport,
    summary="Карточки услуг и статьи базы знаний для индекса rag-service",
)
async def rag_export(session: AsyncSession = Depends(get_session)):
    services = (await session.scalars(select(Service).where(Service.is_active.is_(True)))).all()
    by_service = await synonyms_by_service(session)
    cards = []
    for s in services:
        fields = (s.form_schema or {}).get("fields", [])
        cards.append(
            ServiceCardForRag(
                service_id=s.id,
                code=s.code,
                name=s.name,
                category_id=s.category_id,
                category=s.category.name,
                type=s.type,
                synonyms=service_synonyms(s, by_service),
                keywords=list(s.keywords or []),
                examples=list(s.examples or []),
                required_fields=[
                    {
                        **{k: f.get(k) for k in ("name", "label", "type", "required", "options")},
                        # rag-service получает готовое значение, а не плейсхолдер вроде $last_year
                        "default": resolve_default(f.get("default")),
                    }
                    for f in fields
                    if f.get("source") != "profile" and f.get("type") != "file"
                ],
                auto_fields=[f["name"] for f in fields if f.get("source") == "profile"],
                sla=sla_label(s.sla_days),
                is_finance=s.is_finance,
                external_url=s.external_url,
                business_units=list(s.business_units) if s.business_units else None,
            )
        )
    nodes = (await session.scalars(select(BotNode).where(BotNode.answer.is_not(None)))).all()
    kb = [
        KbArticleForRag(id=n.id, title=n.title, text=n.answer or "", keywords=list(n.keywords or []))
        for n in nodes
    ]
    return RagExport(cards=cards, kb=kb)
