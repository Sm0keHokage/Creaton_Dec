"""Автоответ на письмо в поддержку.
Вариант A: обработчик почты Итилиума спрашивает у портала ссылку на подходящую услугу и отправляет письмо
по своему шаблону. Вариант B: портал получает текст письма и сам отвечает через MailSender."""

import re
from urllib.parse import quote

from sqlalchemy.ext.asyncio import AsyncSession

from portal.config import get_settings
from portal.domain.mail import MailMessage
from portal.integrations.mail.provider import get_mail_sender
from portal.models import SearchLog, Service
from portal.search.holder import get_index
from portal.search.text import normalize
from portal.services.search import find_hits

STEPS = [
    "Откройте портал и напишите, что случилось, своими словами",
    "Выберите услугу из подсказок - форма уже заполнена данными из профиля",
    "Нажмите «Отправить» - номер заявки появится сразу",
]
# На письма роботов не отвечаем, иначе два автоответчика переписываются бесконечно
NO_REPLY = re.compile(r"^(no-?reply|do-?not-?reply|mailer-daemon|postmaster)@", re.IGNORECASE)
AUTO_SUBJECT = re.compile(
    r"^\s*(автоответ|автоматический ответ|auto:|automatic reply|autoreply|auto-reply|out of office|"
    r"undeliverable|delivery status notification|не доставлено)",
    re.IGNORECASE,
)
# Подпись, цитата или пересланное письмо: с такой строки текст в поиск и журнал не идёт (ФИО, телефон)
SIGNATURE = re.compile(
    r"^[ \t]*(--[ \t]*|_{3,}.*|-{3,}.*|>.*|с уважением.*|best regards.*|regards.*|от:.*|from:.*)$",
    re.IGNORECASE | re.MULTILINE,
)


def letter_body(text: str) -> str:
    match = SIGNATURE.search(text)
    return (text[: match.start()] if match else text).strip()


async def autoreply_link(session: AsyncSession, text: str) -> dict:
    settings = get_settings()
    base = settings.public_base_url.rstrip("/")
    index = await get_index(session)
    body = letter_body(text)
    hits, used_fallback = await find_hits(
        index, (body or text)[:2000], 3, False, settings.rag_search_timeout_ms / 1000
    )
    hits = [h for h in hits if h.relevance >= settings.search_empty_threshold]
    service = await session.get(Service, hits[0].service_id) if hits else None
    if service is not None and not service.is_active:
        service = None

    # В журнал - только начало письма, без длинной переписки и подписи с ФИО и телефоном.
    # Строки autoreply не входят в метрики поиска и по умолчанию - в отчёт пустых выдач
    session.add(
        SearchLog(
            employee_id=None,
            query=body[:300],
            normalized_query=normalize(body[:300]),
            source="autoreply",
            results=[{"service_id": h.service_id, "relevance": h.relevance} for h in hits],
            is_empty=service is None,
            used_fallback=used_fallback,
            ended_with_ticket=False,
        )
    )
    await session.commit()

    if service is not None:
        url = f"{base}/services/{service.id}"
        link_text = service.name
    else:
        url = f"{base}/tickets/free?text={quote(text[:300])}"
        link_text = "Заявка своими словами"
    return {
        "service_id": service.id if service else None,
        "service_name": service.name if service else None,
        "url": url,
        "assistant_url": f"{base}/assistant",
        "reply_text": (
            f"Ваше письмо принято. В следующий раз подайте заявку за 30 секунд: {link_text} - {url}"
        ),
        "steps": STEPS,
    }


async def autoreply_mail(session: AsyncSession, sender: str, subject: str, text: str) -> dict:
    """Вариант B: ответ на письмо в поддержку уходит из портала."""
    link = await autoreply_link(session, text)
    subject = " ".join(subject.split())
    if not subject:
        reply_subject = "Ваше обращение в поддержку"
    elif subject.lower().startswith("re:"):
        reply_subject = subject
    else:
        reply_subject = f"Re: {subject}"
    body = "\n".join(
        [
            "Здравствуйте!",
            "",
            link["reply_text"],
            "",
            "Как подать заявку через портал:",
            *(f"{n}. {step}" for n, step in enumerate(STEPS, 1)),
            "",
            f"Помощник портала подскажет и оформит заявку: {link['assistant_url']}",
        ]
    )
    sent = False
    # Роботам и автоответчикам не отвечаем: иначе два автоответчика переписываются бесконечно
    if not NO_REPLY.match(sender) and not AUTO_SUBJECT.match(subject):
        sent = await get_mail_sender().send(MailMessage(to=sender, subject=reply_subject, text=body))
    return {**link, "to": sender, "subject": reply_subject, "text": body, "sent": sent}
