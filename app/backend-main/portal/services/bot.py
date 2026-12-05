"""Помощник: стартовое меню, диалог через rag-service, заявка из диалога, обратная связь."""

import asyncio
import logging
import re
import time
from collections.abc import Awaitable
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.clock import utcnow
from portal.config import get_settings
from portal.domain.rag import AssistCandidate, AssistRequest, AssistResult, KbArticle
from portal.domain.user import CurrentUser
from portal.exceptions import FormError
from portal.integrations.gateway.provider import get_gateway
from portal.integrations.gateway.rag_client import GatewayRagClient
from portal.integrations.rag.parsing import field_question
from portal.integrations.rag.provider import get_http_rag
from portal.integrations.rag.stub_client import StubRagClient
from portal.models import BotEvent, BotNode, Category, SearchLog, Service, Ticket
from portal.observability.metrics import RAG_FALLBACKS
from portal.schemas.bot import BotButton, BotMessage, BotReply, BotSource, DraftField, TicketDraft
from portal.schemas.catalog import CategoryShort
from portal.search.holder import get_index, service_synonyms, synonyms_by_service
from portal.search.text import normalize
from portal.services.catalog import favorite_ids, sla_label, to_card, visible_for_bu
from portal.services.forms import resolve_default, validate_fields
from portal.services.search import hit_order
from portal.services.stats import history_values, popularity_map
from portal.services.tickets import create_free_form, create_ticket, to_short

log = logging.getLogger(__name__)

PROFILE_FIELDS = ["fio", "phone", "department", "business_unit"]
MAIN_MENU = BotButton(label="Главное меню", action="start")

# Нажатия меню не должны попадать в текст заявки: это навигация, а не вопрос.
MENU_TEXTS = {
    "мои заявки",
    "создать заявку",
    "справки",
    "контакты",
    "позвать оператора",
    "главное меню",
    "назад",
    "да",
    "нет",
    "это помогло",
    "не помогло",
    "оформить заявку своими словами",
    "оформить заявку",
    "повторить",
    "на главную",
    "открыть в портале",
}
GREETING_RE = re.compile(
    r"^(привет|здравствуйте|добрый день|добрый вечер|хай|hello)[\s!,.-]+",
    re.IGNORECASE,
)
# Сколько близких услуг показать, когда Помощник не выбрал одну
SUGGESTED_SERVICES = 3
# Короткие реплики не ищем по каталогу: иначе «привет» получает «не нашёл услугу»
GREETINGS = {
    "привет",
    "приветствую",
    "здравствуйте",
    "здравствуй",
    "добрый день",
    "добрый вечер",
    "доброе утро",
    "доброго дня",
    "хай",
    "hello",
    "hi",
}
THANKS = {"спасибо", "благодарю", "спс", "thanks", "thank you"}
BYE = {"пока", "до свидания", "до встречи", "bye"}
# «Привет, не работает принтер» - приветствие в начале не должно мешать поиску
GREETING_PREFIX = re.compile(
    r"^\s*(привет|приветствую|здравствуйте|здравствуй|добрый день|добрый вечер|доброе утро|"
    r"доброго дня|хай|hello|hi)\s*[!,.:;\-–—]?\s*",
    re.IGNORECASE,
)
FEEDBACK_BUTTONS = [
    BotButton(label="Это помогло", action="helped"),
    BotButton(label="Не помогло", action="not_helped"),
]
# Журнал Помощника (ИИ-13) - строки search_log с этим source
JOURNAL_SOURCE = "bot"
JOURNAL_META = (
    "mode",
    "provider",
    "model",
    "latency_ms",
    "model_latency_ms",
    "attempts",
    "fallback",
    "intent",
)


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


def first_name(user: CurrentUser) -> str:
    parts = user.employee.fio.split()
    return parts[1] if len(parts) > 1 else user.employee.fio


def strip_greeting(text: str) -> str:
    """Убирает приветствие в начале, если после него есть содержательный запрос."""
    cleaned = GREETING_PREFIX.sub("", text, count=1).strip()
    return cleaned if len(cleaned) >= 3 else text.strip()


async def smalltalk(session: AsyncSession, user: CurrentUser, text: str) -> BotReply | None:
    """Приветствие, благодарность и прощание - без поиска по каталогу и без «не нашёл услугу»."""
    normalized = normalize(text)
    if normalized in GREETINGS:
        return BotReply(
            messages=[
                BotMessage(
                    text=f"{first_name(user)}, чем помочь? Напишите своими словами или выберите кнопку."
                )
            ],
            buttons=await quick_buttons(session),
        )
    if normalized in THANKS:
        return BotReply(
            messages=[BotMessage(text="Пожалуйста! Если что-то ещё — пишите.")],
            buttons=[MAIN_MENU],
        )
    if normalized in BYE:
        return BotReply(
            messages=[BotMessage(text="До связи! Если понадобится помощь — я здесь.")],
            buttons=[MAIN_MENU],
        )
    return None


async def start(session: AsyncSession, user: CurrentUser) -> BotReply:
    await log_event(session, user, "open")
    await session.commit()
    return BotReply(
        messages=[
            BotMessage(text=f"{first_name(user)}, чем помочь? Напишите своими словами или выберите кнопку.")
        ],
        buttons=await quick_buttons(session),
    )


def _form_fields(service: Service) -> list[dict[str, Any]]:
    return [f for f in (service.form_schema or {}).get("fields", []) if f.get("source") != "profile"]


def _available(service: Service | None, user: CurrentUser) -> bool:
    return service is not None and service.is_active and visible_for_bu(service, user.employee.business_unit)


def _assist_fields(service: Service) -> list[dict[str, Any]]:
    """Поля формы для ассистента: значения по умолчанию вычислены ($last_year - прошлый год), как в форме."""
    return [
        {**f, "default": resolve_default(f["default"])} if "default" in f else f
        for f in _form_fields(service)
    ]


async def _candidates(session: AsyncSession, user: CurrentUser | None) -> dict[int, AssistCandidate]:
    """Услуги для ассистента, включая карточки-переходы (ИИ-16).
    Без сотрудника (проверка из CLI) - все активные, без фильтра по БЕ и без истории заявок."""
    services = (await session.scalars(select(Service).where(Service.is_active.is_(True)))).all()
    by_service = await synonyms_by_service(session)
    prefill = await history_values(session, user.id) if user is not None else {}
    return {
        s.id: AssistCandidate(
            service_id=s.id,
            name=s.name,
            form_fields=_assist_fields(s),
            category=s.category.name,
            # синонимы карточки и словаря, как в своём индексе и выгрузке для rag-service
            synonyms=service_synonyms(s, by_service),
            examples=list(s.examples or []),
            external=bool(s.external_url),
            is_finance=s.is_finance,
            prefill=prefill.get(s.id, {}),
        )
        for s in services
        if user is None or _available(s, user)
    }


async def _kb(session: AsyncSession) -> list[KbArticle]:
    nodes = (await session.scalars(select(BotNode).where(BotNode.answer.is_not(None)))).all()
    return [
        KbArticle(id=n.id, title=n.title, text=n.answer or "", keywords=list(n.keywords or [])) for n in nodes
    ]


async def _or_stub(
    call: Awaitable[AssistResult], limit_s: float, stub: StubRagClient, request: AssistRequest, mode: str
) -> AssistResult:
    try:
        result = await asyncio.wait_for(call, timeout=limit_s)
    except Exception as exc:  # noqa: BLE001
        # Шлюз, модель или rag-service недоступны: Помощник отвечает по своей базе
        log.warning("%s assist failed, using stub: %r", mode, exc)
        RAG_FALLBACKS.labels("assist").inc()
        result = await stub.assist(request)
        result.meta["fallback"] = f"{mode}_error"
        return result
    result.meta.setdefault("mode", mode)
    return result


async def _assist(session: AsyncSession, user: CurrentUser, request: AssistRequest) -> AssistResult:
    settings = get_settings()
    index, candidates, kb = await get_index(session), await _candidates(session, user), await _kb(session)
    order = await hit_order(session, user, {sid for sid, c in candidates.items() if c.is_finance})
    stub = StubRagClient(index, candidates, kb, settings.search_empty_threshold, order)
    gateway = get_gateway()
    rag = get_http_rag() if gateway is None else None
    started = time.perf_counter()
    if gateway is not None:
        client = GatewayRagClient(
            index,
            candidates,
            kb,
            settings.search_empty_threshold,
            gateway,
            settings.ai_gateway_provider,
            order,
        )
        result = await _or_stub(
            client.assist(request), settings.ai_gateway_timeout_s, stub, request, "gateway"
        )
    elif rag is not None:
        result = await _or_stub(rag.assist(request), settings.rag_assist_timeout_s, stub, request, "http")
    else:
        result = await stub.assist(request)
    # ИИ-11: время ответа Помощника целиком - поиск, модель и проверка
    result.meta["latency_ms"] = round((time.perf_counter() - started) * 1000)
    return result


def _journal(session: AsyncSession, user: CurrentUser, text: str, result: AssistResult) -> None:
    """ИИ-13: запрос, найденные услуги и выбор ассистента. Заявка из диалога закрывает строку
    (_journal_row), исправление услуги сотрудником или 1-й линией - в отчёте /reports/corrections."""
    picked = result.service_id if result.kind in ("service", "clarify") else None
    session.add(
        SearchLog(
            employee_id=user.id,
            query=text[:2000],
            normalized_query=normalize(text)[:2000],
            source=JOURNAL_SOURCE,
            results=result.candidates,
            is_empty=not result.candidates,
            used_fallback=bool(result.meta.get("fallback")),
            ended_with_ticket=False,
            details={
                "kind": result.kind,
                "picked_service_id": picked,
                **{k: result.meta[k] for k in JOURNAL_META if k in result.meta},
            },
        )
    )


async def _journal_row(session: AsyncSession, user: CurrentUser) -> int | None:
    """Последний запрос сотрудника к Помощнику в окне поисковой сессии, ещё без заявки."""
    since = utcnow() - timedelta(minutes=get_settings().search_session_minutes)
    return await session.scalar(
        select(SearchLog.id)
        .where(
            SearchLog.employee_id == user.id,
            SearchLog.source == JOURNAL_SOURCE,
            SearchLog.ended_with_ticket.is_(False),
            SearchLog.created_at >= since,
        )
        .order_by(SearchLog.created_at.desc(), SearchLog.id.desc())
        .limit(1)
    )


async def make_draft(
    session: AsyncSession,
    user: CurrentUser,
    service: Service,
    values: dict[str, Any],
    missing: list[str] | None = None,
    awaiting: str | None = None,
) -> TicketDraft:
    merged: dict[str, Any] = {}
    shown: list[DraftField] = []
    for f in _form_fields(service):
        if f.get("type") == "file":
            continue
        # Плейсхолдер вроде $last_year может прийти и от rag-service
        value = resolve_default(values.get(f["name"]))
        if value in (None, ""):
            value = resolve_default(f.get("default"))
        if value not in (None, ""):
            merged[f["name"]] = value
        shown.append(
            DraftField(
                name=f["name"],
                label=f.get("label", f["name"]),
                value=value,
                type=f.get("type", "text"),
                required=bool(f.get("required")),
                options=f.get("options"),
            )
        )
    parts = [f"{d.label}: {d.value}" for d in shown if d.value not in (None, "")]
    summary = f"{service.name}" + (f" ({'; '.join(parts)})" if parts else "")
    card = to_card(
        service,
        await popularity_map(session),
        await favorite_ids(session, user.id),
        business_unit=user.employee.business_unit,
    )
    return TicketDraft(
        service=card,
        summary=f"Создать заявку: {summary}. Срок - {sla_label(service.sla_days)}. Оформить?",
        fields=shown,
        values=merged,
        missing_fields=missing or [],
        awaiting_field=awaiting,
    )


def _edit_button(service_id: int) -> BotButton:
    return BotButton(label="Изменить", action="edit", service_id=service_id, url=f"/tickets/new/{service_id}")


def _draft_buttons(service_id: int) -> list[BotButton]:
    return [BotButton(label="Отправить", action="confirm", service_id=service_id), _edit_button(service_id)]


def _clarify_buttons(service_id: int, field_def: dict[str, Any] | None) -> list[BotButton]:
    field_def = field_def or {}
    options: list[str] = []
    if field_def.get("type") == "select":
        options = field_def.get("options") or []
    elif field_def.get("type") == "checkbox":
        options = ["Да", "Нет"]
    # Вариант ответа - кнопка без action: фронтенд отправляет её label в /bot/message вместе с draft
    return [
        *(BotButton(label=o, service_id=service_id) for o in options),
        _edit_button(service_id),
        BotButton(label="Позвать оператора", action="operator"),
    ]


def _check_draft(
    service: Service, draft: TicketDraft, user: CurrentUser
) -> tuple[dict[str, Any], str] | None:
    """Черновик проверяется тем же кодом, что и заявка: «Отправить» не должно заканчиваться 422.
    Возвращает первое поле с ошибкой и текст ошибки."""
    fields = [f for f in _form_fields(service) if f.get("type") != "file"]
    try:
        cleaned = validate_fields(service.form_schema or {}, draft.values, user)
    except FormError as exc:
        bad = [f for f in fields if f["name"] in exc.errors]
        draft.missing_fields = [f["name"] for f in bad]
        draft.awaiting_field = bad[0]["name"]
        return bad[0], exc.errors[bad[0]["name"]]
    names = {f["name"] for f in fields}
    draft.values = {k: v for k, v in cleaned.items() if k in names}
    return None


def _external_reply(service: Service) -> BotReply:
    return BotReply(
        messages=[BotMessage(text=f"«{service.name}» оформляется во внешней системе.")],
        buttons=[BotButton(label="Перейти", action="open_portal", url=service.external_url)],
    )


async def _draft_reply(
    session: AsyncSession, user: CurrentUser, service: Service, result: AssistResult
) -> BotReply:
    draft = await make_draft(
        session, user, service, result.fields, result.missing_fields, result.awaiting_field
    )
    reply = BotReply(messages=[], draft=draft)
    fields = {f["name"]: f for f in _form_fields(service)}
    if result.kind == "clarify" and (result.question or draft.awaiting_field in fields):
        field_def = fields.get(draft.awaiting_field or "")
        reply.messages.append(BotMessage(text=result.question or field_question(field_def)))
        reply.buttons.extend(_clarify_buttons(service.id, field_def))
        return reply
    problem = _check_draft(service, draft, user)
    if problem is not None:
        field_def, error = problem
        question = field_question(field_def)
        if draft.values.get(field_def["name"]) not in (None, ""):
            question = f"{error}. {question}"
        reply.messages.append(BotMessage(text=question))
        reply.buttons.extend(_clarify_buttons(service.id, field_def))
        return reply
    reply.messages.append(BotMessage(text=draft.summary))
    reply.buttons.extend(_draft_buttons(service.id))
    return reply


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
            BotMessage(
                text=node.answer,
                source=None
                if node.title.lower().strip(" .,!?:;—-") in MENU_TEXTS
                else BotSource(type="bot_node", id=node.id, title=node.title),
            )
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
            if _available(service, user):
                if service.external_url:
                    sub = _external_reply(service)
                else:
                    result = AssistResult(kind="service", service_id=service.id)
                    sub = await _draft_reply(session, user, service, result)
                reply.draft = sub.draft
                reply.messages.extend(sub.messages)
                reply.buttons.extend(sub.buttons)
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
    small = await smalltalk(session, user, text)
    if small is not None:
        await session.commit()
        return small
    text = strip_greeting(text)
    request = AssistRequest(
        message=text,
        history=history,
        auto_fields=PROFILE_FIELDS,
        draft=draft,
        business_unit=user.employee.business_unit,
    )
    result = await _assist(session, user, request)
    # Ответ на уточняющий вопрос - тот же запрос, в журнал не пишется
    if not (draft and draft.get("service_id") and draft.get("awaiting_field")):
        _journal(session, user, text, result)
    reply = BotReply(messages=[])
    if result.kind in ("service", "clarify") and result.service_id is not None:
        service = await session.get(Service, result.service_id)
        # Услугу другой бизнес-единицы не предлагаем: ниже - заявка своими словами или оператор
        if _available(service, user):
            if service.external_url:
                reply = _external_reply(service)
                reply.buttons.append(MAIN_MENU)
            else:
                reply = await _draft_reply(session, user, service, result)
            await session.commit()
            return reply
    if result.kind == "choose" and result.question:
        reply.messages.append(BotMessage(text=result.question))
        for item in result.candidates[:3]:
            service = await session.get(Service, item["service_id"])
            if _available(service, user):
                reply.buttons.append(BotButton(label=service.name, service_id=service.id))
        if reply.buttons:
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
    if result.kind == "clarify" and result.service_id is None and result.question:
        # rag-service переспрашивает, не выбрав услугу («машина» - автомобиль или виртуальная?)
        reply.messages.append(BotMessage(text=result.question))
    elif result.kind == "not_found" and result.meta.get("intent") == "question":
        # ИИ-8: вопрос, ответа на который нет в базе знаний - говорим об этом и зовём оператора
        reply.messages.append(BotMessage(text="В базе знаний нет готового ответа на этот вопрос."))
    else:
        reply.messages.append(BotMessage(text="Не нашёл точно подходящую услугу."))
    # Не тупик: поиск уже нашёл близкие услуги - показываем до трёх кнопками
    suggested = 0
    for item in result.candidates or []:
        if suggested == SUGGESTED_SERVICES:
            break
        service = await session.get(Service, item["service_id"])
        if _available(service, user):
            reply.buttons.append(BotButton(label=service.name, service_id=service.id))
            suggested += 1
    reply.messages.append(
        BotMessage(
            text="Возможно, подойдёт одна из услуг ниже. Или оформите заявку своими словами."
            if suggested
            else "Могу оформить заявку своими словами или позвать оператора."
        )
    )
    if result.suggested_category_id:
        category = await session.get(Category, result.suggested_category_id)
        if category is not None:
            reply.suggested_category = CategoryShort(id=category.id, code=category.code, name=category.name)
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
    ticket = await create_ticket(
        session, user, service_id, fields, search_id=await _journal_row(session, user), source="bot"
    )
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


def _clean_dialog_line(value: str) -> str:
    return " ".join(value.split()).strip(" -—.,")


def _is_menu_line(value: str) -> bool:
    key = value.lower().strip(" .,!?:;—-")
    return key in MENU_TEXTS or key.startswith("источник:")


def ticket_title(text: str) -> str:
    """Первая строка заявки: без переносов, с заглавной буквы."""
    compact = " ".join(text.split())[:120]
    return compact[:1].upper() + compact[1:] if compact else compact


def dialog_text(history: list[dict[str, str]], extra: str | None = None) -> str:
    """Только содержательные реплики сотрудника: без кнопок меню, приветствий и повторов.

    Если вопрос разбили на несколько сообщений, продолжения приклеиваются к предыдущей строке:
    «не работает» + «принтер» -> «не работает принтер».
    """
    raw: list[str] = []
    for item in history:
        if item.get("role") != "user":
            continue
        line = _clean_dialog_line(item.get("text") or "")
        if line and not _is_menu_line(line):
            raw.append(line)
    if extra:
        line = _clean_dialog_line(extra)
        if line and not _is_menu_line(line):
            raw.append(line)

    cleaned: list[str] = []
    for line in raw:
        line = GREETING_RE.sub("", line, count=1).strip(" ,!.-")
        if len(line) >= 2:
            cleaned.append(line)

    unique: list[str] = []
    seen: set[str] = set()
    for line in cleaned:
        key = line.lower().rstrip(" .!?")
        if key in seen:
            continue
        seen.add(key)
        unique.append(line)

    merged: list[str] = []
    for line in unique:
        if merged and (line[0].islower() or merged[-1].endswith((":", ",", "—", "-"))):
            merged[-1] = f"{merged[-1]} {line}"
        else:
            merged.append(line)
    return "\n".join(merged).strip()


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
    session: AsyncSession,
    user: CurrentUser,
    history: list[dict[str, str]],
    text: str | None,
    suggested_category_id: int | None = None,
) -> BotReply:
    body = dialog_text(history, text)
    compact = " ".join(body.split())
    if len(compact) < 3:
        return BotReply(messages=[BotMessage(text="Опишите, пожалуйста, что случилось.")])
    title = ticket_title(compact)
    ticket = await create_free_form(
        session,
        user,
        title,
        body,
        search_id=await _journal_row(session, user),
        source="bot",
        suggested_category_id=suggested_category_id,
    )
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
    session: AsyncSession,
    user: CurrentUser,
    history: list[dict[str, str]],
    text: str | None,
    suggested_category_id: int | None = None,
) -> BotReply:
    """Переход к человеку. Пока чата оператора нет: диалог уходит заявкой на 1-ю линию."""
    await log_event(session, user, "operator", {"messages": len(history)})
    await session.commit()
    body = dialog_text(history, text) or "Сотрудник позвал оператора из Помощника"
    title = ticket_title(body)
    ticket = await create_free_form(
        session,
        user,
        title,
        body,
        search_id=await _journal_row(session, user),
        source="bot_operator",
        suggested_category_id=suggested_category_id,
    )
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
