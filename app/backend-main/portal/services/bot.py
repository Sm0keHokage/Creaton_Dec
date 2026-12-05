"""Помощник: стартовое меню, диалог через rag-service, заявка из диалога, обратная связь."""

import asyncio
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.config import get_settings
from portal.domain.rag import AssistCandidate, AssistRequest, AssistResult, KbArticle
from portal.domain.user import CurrentUser
from portal.integrations.gateway.provider import get_gateway
from portal.integrations.gateway.rag_client import GatewayRagClient
from portal.integrations.rag.provider import get_http_rag
from portal.integrations.rag.stub_client import StubRagClient
from portal.models import BotEvent, BotNode, Service, Ticket
from portal.observability.metrics import RAG_FALLBACKS
from portal.schemas.bot import BotButton, BotMessage, BotReply, BotSource, DraftField, TicketDraft
from portal.search.holder import get_index
from portal.services.catalog import favorite_ids, sla_label, to_card
from portal.services.forms import resolve_default
from portal.services.stats import popularity_map
from portal.services.tickets import create_free_form, create_ticket, to_short

log = logging.getLogger(__name__)

PROFILE_FIELDS = ["fio", "phone", "department", "business_unit"]
MAIN_MENU = BotButton(label="Главное меню", action="start")
FEEDBACK_BUTTONS = [
    BotButton(label="Это помогло", action="helped"),
    BotButton(label="Не помогло", action="not_helped"),
]


async def log_event(
    session: AsyncSession, user: CurrentUser, kind: str, payload: dict[str, Any] | None = None
):
    session.add(BotEvent(employee_id=user.id, type=kind, payload=payload or {}))


async def quick_buttons(session: AsyncSession) -> list[BotButton]:
    nodes = (
        await session.scalars(
            select(BotNode)
            .where(BotNode.parent_id.is_(None), BotNode.is_quick.is_(True))
            .order_by(BotNode.sort_order)
        )
    ).all()
    return [BotButton(label=n.title, node_id=n.id) for n in nodes]


async def start(session: AsyncSession, user: CurrentUser) -> BotReply:
    await log_event(session, user, "open")
    await session.commit()
    first_name = user.employee.fio.split()[1] if len(user.employee.fio.split()) > 1 else user.employee.fio
    return BotReply(
        messages=[BotMessage(text=f"{first_name}, чем помочь? Напишите своими словами или выберите кнопку.")],
        buttons=await quick_buttons(session),
    )


async def _candidates(session: AsyncSession) -> dict[int, AssistCandidate]:
    services = (
        await session.scalars(
            select(Service).where(Service.is_active.is_(True), Service.external_url.is_(None))
        )
    ).all()
    return {
        s.id: AssistCandidate(
            service_id=s.id,
            name=s.name,
            form_fields=[f for f in (s.form_schema or {}).get("fields", []) if f.get("source") != "profile"],
            category=s.category.name,
            synonyms=list(s.synonyms or []),
            examples=list(s.examples or []),
        )
        for s in services
    }


async def _kb(session: AsyncSession) -> list[KbArticle]:
    nodes = (await session.scalars(select(BotNode).where(BotNode.answer.is_not(None)))).all()
    return [
        KbArticle(id=n.id, title=n.title, text=n.answer or "", keywords=list(n.keywords or [])) for n in nodes
    ]


async def _assist(session: AsyncSession, request: AssistRequest) -> AssistResult:
    settings = get_settings()
    index, candidates, kb = await get_index(session), await _candidates(session), await _kb(session)
    stub = StubRagClient(index, candidates, kb, settings.search_empty_threshold)
    gateway = get_gateway()
    if gateway is not None:
        client = GatewayRagClient(
            index, candidates, kb, settings.search_empty_threshold, gateway, settings.ai_gateway_provider
        )
        try:
            return await asyncio.wait_for(client.assist(request), timeout=settings.ai_gateway_timeout_s)
        except Exception as exc:  # noqa: BLE001
            # Шлюз или модель недоступны: Помощник отвечает по своей базе
            log.warning("ai-gateway assist failed, using stub: %r", exc)
            RAG_FALLBACKS.labels("assist").inc()
            return await stub.assist(request)
    rag = get_http_rag()
    if rag is not None:
        try:
            return await asyncio.wait_for(rag.assist(request), timeout=settings.rag_assist_timeout_s)
        except Exception as exc:  # noqa: BLE001
            log.warning("rag-service assist failed, using stub: %r", exc)
            RAG_FALLBACKS.labels("assist").inc()
    return await stub.assist(request)


async def make_draft(
    session: AsyncSession,
    user: CurrentUser,
    service: Service,
    values: dict[str, Any],
    missing: list[str] | None = None,
    awaiting: str | None = None,
) -> TicketDraft:
    fields = [f for f in (service.form_schema or {}).get("fields", []) if f.get("source") != "profile"]
    merged: dict[str, Any] = {}
    shown: list[DraftField] = []
    for f in fields:
        if f.get("type") == "file":
            continue
        value = values.get(f["name"])
        if value in (None, ""):
            value = resolve_default(f.get("default"))
        if value not in (None, ""):
            merged[f["name"]] = value
        shown.append(DraftField(name=f["name"], label=f.get("label", f["name"]), value=value))
    parts = [f"{d.label}: {d.value}" for d in shown if d.value not in (None, "")]
    summary = f"{service.name}" + (f" ({'; '.join(parts)})" if parts else "")
    card = to_card(service, await popularity_map(session), await favorite_ids(session, user.id))
    return TicketDraft(
        service=card,
        summary=f"Создать заявку: {summary}. Срок - {sla_label(service.sla_days)}. Оформить?",
        fields=shown,
        values=merged,
        missing_fields=missing or [],
        awaiting_field=awaiting,
    )


def _draft_buttons(service_id: int) -> list[BotButton]:
    return [
        BotButton(label="Отправить", action="confirm", service_id=service_id),
        BotButton(label="Изменить", action="edit", service_id=service_id, url=f"/tickets/new/{service_id}"),
    ]


async def _recent_tickets(session: AsyncSession, user: CurrentUser) -> list[Ticket]:
    return list(
        (
            await session.scalars(
                select(Ticket)
                .where(Ticket.employee_id == user.id)
                .order_by(Ticket.created_at.desc())
                .limit(5)
            )
        ).all()
    )


async def press_node(session: AsyncSession, user: CurrentUser, node: BotNode) -> BotReply:
    await log_event(session, user, "button", {"node_id": node.id, "code": node.code})
    children = (
        await session.scalars(
            select(BotNode).where(BotNode.parent_id == node.id).order_by(BotNode.sort_order)
        )
    ).all()
    reply = BotReply(messages=[])
    if node.answer:
        reply.messages.append(
            BotMessage(text=node.answer, source=BotSource(type="bot_node", id=node.id, title=node.title))
        )
    for action in node.actions or []:
        kind = action.get("type")
        if kind == "my_tickets":
            tickets = await _recent_tickets(session, user)
            reply.tickets = [to_short(t) for t in tickets]
            if not tickets:
                reply.messages.append(BotMessage(text="Заявок через портал пока нет."))
        elif kind == "service":
            service = await session.scalar(select(Service).where(Service.code == action.get("service_code")))
            if service is not None and service.is_active:
                draft = await make_draft(session, user, service, {})
                reply.draft = draft
                reply.messages.append(BotMessage(text=draft.summary))
                reply.buttons.extend(_draft_buttons(service.id))
        elif kind == "link":
            reply.buttons.append(
                BotButton(label=action.get("label", "Открыть"), action="open_portal", url=action.get("url"))
            )
        elif kind == "operator":
            reply.buttons.append(BotButton(label="Позвать оператора", action="operator"))
        elif kind == "free_text":
            reply.messages.append(BotMessage(text=action.get("prompt", "Опишите своими словами, что нужно.")))
    reply.buttons.extend(BotButton(label=c.title, node_id=c.id) for c in children)
    if not children and node.answer:
        reply.feedback = True
        reply.buttons.extend(FEEDBACK_BUTTONS)
    reply.buttons.append(MAIN_MENU)
    if not reply.messages:
        reply.messages.append(BotMessage(text=node.title))
    await session.commit()
    return reply


async def message(
    session: AsyncSession,
    user: CurrentUser,
    text: str,
    history: list[dict[str, str]],
    draft: dict[str, Any] | None,
) -> BotReply:
    await log_event(session, user, "message", {"length": len(text)})
    result = await _assist(
        session, AssistRequest(message=text, history=history, auto_fields=PROFILE_FIELDS, draft=draft)
    )
    reply = BotReply(messages=[])
    if result.kind in ("service", "clarify") and result.service_id is not None:
        service = await session.get(Service, result.service_id)
        if service is not None and service.is_active:
            draft_out = await make_draft(
                session, user, service, result.fields, result.missing_fields, result.awaiting_field
            )
            reply.draft = draft_out
            if result.kind == "clarify" and result.question:
                reply.messages.append(BotMessage(text=result.question))
            else:
                reply.messages.append(BotMessage(text=draft_out.summary))
                reply.buttons.extend(_draft_buttons(service.id))
            await session.commit()
            return reply
    if result.kind == "answer" and result.answer:
        source = result.source or {}
        reply.messages.append(
            BotMessage(
                text=result.answer,
                source=BotSource(
                    type=source.get("type", "kb"), id=source.get("id"), title=source.get("title", "")
                ),
            )
        )
        reply.feedback = True
        reply.buttons.extend(FEEDBACK_BUTTONS)
        await session.commit()
        return reply
    # Ответа нет: заявка своими словами или оператор
    reply.messages.append(
        BotMessage(
            text="Не нашёл подходящую услугу. Могу оформить заявку своими словами или позвать оператора."
        )
    )
    reply.free_form_text = text
    reply.buttons.extend(
        [
            BotButton(label="Оформить заявку своими словами", action="free_form"),
            BotButton(label="Позвать оператора", action="operator"),
        ]
    )
    await session.commit()
    return reply


async def confirm(
    session: AsyncSession, user: CurrentUser, service_id: int, fields: dict[str, Any]
) -> BotReply:
    ticket = await create_ticket(session, user, service_id, fields, source="bot")
    await log_event(session, user, "ticket", {"ticket_id": ticket.id, "service_id": service_id})
    await session.commit()
    sla = ticket.service.sla_days if ticket.service else None
    text = f"Заявка № {ticket.number} создана" + (f", срок - {sla_label(sla)}" if sla else "") + "."
    return BotReply(
        messages=[BotMessage(text=text)],
        ticket=to_short(ticket),
        buttons=[
            BotButton(label="Открыть в портале", action="open_portal", url=f"/tickets/{ticket.id}"),
            MAIN_MENU,
        ],
    )


def dialog_text(history: list[dict[str, str]], extra: str | None = None) -> str:
    parts = [h["text"] for h in history if h.get("role") == "user" and h.get("text")]
    if extra:
        parts.append(extra)
    return "\n".join(parts).strip()


async def feedback(
    session: AsyncSession,
    user: CurrentUser,
    helped: bool,
    history: list[dict[str, str]],
    context: dict[str, Any],
) -> BotReply:
    await log_event(session, user, "helped" if helped else "not_helped", context)
    await session.commit()
    if helped:
        return BotReply(
            messages=[BotMessage(text="Рад помочь! Если что-то ещё - пишите.")], buttons=[MAIN_MENU]
        )
    # После «Не помогло» - заявка из текста диалога или оператор
    return BotReply(
        messages=[BotMessage(text="Жаль. Оформить заявку из текста диалога или позвать оператора?")],
        buttons=[
            BotButton(label="Оформить заявку", action="free_form"),
            BotButton(label="Позвать оператора", action="operator"),
            MAIN_MENU,
        ],
        free_form_text=dialog_text(history),
    )


async def free_form_from_dialog(
    session: AsyncSession, user: CurrentUser, history: list[dict[str, str]], text: str | None
) -> BotReply:
    body = dialog_text(history, text)
    if len(body) < 3:
        return BotReply(messages=[BotMessage(text="Опишите, пожалуйста, что случилось.")])
    first_line = body.splitlines()[0][:200]
    ticket = await create_free_form(session, user, first_line, body, source="bot")
    await log_event(session, user, "ticket", {"ticket_id": ticket.id, "free_form": True})
    await session.commit()
    return BotReply(
        messages=[BotMessage(text=f"Заявка № {ticket.number} создана и передана на 1-ю линию.")],
        ticket=to_short(ticket),
        buttons=[
            BotButton(label="Открыть в портале", action="open_portal", url=f"/tickets/{ticket.id}"),
            MAIN_MENU,
        ],
    )


async def operator(
    session: AsyncSession, user: CurrentUser, history: list[dict[str, str]], text: str | None
) -> BotReply:
    """Переход к человеку. Пока чата оператора нет: диалог уходит заявкой на 1-ю линию."""
    await log_event(session, user, "operator", {"messages": len(history)})
    await session.commit()
    body = dialog_text(history, text) or "Сотрудник позвал оператора из Помощника"
    ticket = await create_free_form(session, user, body.splitlines()[0][:200], body, source="bot_operator")
    return BotReply(
        messages=[
            BotMessage(
                text=f"Передал ваш вопрос оператору 1-й линии (заявка № {ticket.number}). "
                "Ответ придёт в заявку и на почту."
            )
        ],
        ticket=to_short(ticket),
        buttons=[
            BotButton(label="Открыть в портале", action="open_portal", url=f"/tickets/{ticket.id}"),
            MAIN_MENU,
        ],
    )
