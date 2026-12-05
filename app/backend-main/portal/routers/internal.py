"""Вызовы от других систем по внутреннему ключу X-Internal-Key."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.db import get_session
from portal.dependencies import require_internal_key
from portal.models import BotNode, Service
from portal.schemas.internal import AutoreplyOut, KbArticleForRag, RagExport, ServiceCardForRag
from portal.services.autoreply import autoreply_link
from portal.services.catalog import sla_label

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


@router.get(
    "/internal/rag/export",
    response_model=RagExport,
    summary="Карточки услуг и статьи базы знаний для индекса rag-service",
)
async def rag_export(session: AsyncSession = Depends(get_session)):
    services = (await session.scalars(select(Service).where(Service.is_active.is_(True)))).all()
    cards = []
    for s in services:
        fields = (s.form_schema or {}).get("fields", [])
        cards.append(
            ServiceCardForRag(
                service_id=s.id,
                code=s.code,
                name=s.name,
                category=s.category.name,
                type=s.type,
                synonyms=list(s.synonyms or []),
                keywords=list(s.keywords or []),
                examples=list(s.examples or []),
                required_fields=[
                    {k: f.get(k) for k in ("name", "label", "type", "required", "options", "default")}
                    for f in fields
                    if f.get("source") != "profile" and f.get("type") != "file"
                ],
                auto_fields=[f["name"] for f in fields if f.get("source") == "profile"],
                sla=sla_label(s.sla_days),
                is_finance=s.is_finance,
                external_url=s.external_url,
            )
        )
    nodes = (await session.scalars(select(BotNode).where(BotNode.answer.is_not(None)))).all()
    kb = [
        KbArticleForRag(id=n.id, title=n.title, text=n.answer or "", keywords=list(n.keywords or []))
        for n in nodes
    ]
    return RagExport(cards=cards, kb=kb)
