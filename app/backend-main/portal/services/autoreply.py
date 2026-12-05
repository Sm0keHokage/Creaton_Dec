"""Автоответ на письмо в поддержку (ФТ-53), вариант A: обработчик почты Итилиума спрашивает у портала
ссылку на подходящую услугу и отправляет письмо по своему шаблону."""

from urllib.parse import quote

from sqlalchemy.ext.asyncio import AsyncSession

from portal.config import get_settings
from portal.models import SearchLog, Service
from portal.search.holder import get_index
from portal.search.text import normalize
from portal.services.search import find_hits

STEPS = [
    "Откройте портал и напишите, что случилось, своими словами",
    "Выберите услугу из подсказок - форма уже заполнена данными из профиля",
    "Нажмите «Отправить» - номер заявки появится сразу",
]


async def autoreply_link(session: AsyncSession, text: str) -> dict:
    settings = get_settings()
    base = settings.public_base_url.rstrip("/")
    index = await get_index(session)
    hits, used_fallback = await find_hits(index, text[:2000], 3, False, settings.rag_search_timeout_ms / 1000)
    hits = [h for h in hits if h.relevance >= settings.search_empty_threshold]
    service = await session.get(Service, hits[0].service_id) if hits else None
    if service is not None and not service.is_active:
        service = None

    session.add(
        SearchLog(
            employee_id=None,
            query=text[:2000],
            normalized_query=normalize(text)[:2000],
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
