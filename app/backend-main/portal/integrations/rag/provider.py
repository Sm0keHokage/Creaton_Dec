"""rag-service: поиск по смыслу и ИИ-ассистент (План_RAG_и_локальная_модель.md).

Бэкенд портала сам с моделями не работает. Две реализации:
- HttpRagClient - вызовы rag-service по HTTP (контракт описан в README);
- StubRagClient - заглушка: поиск по названию и синонимам из своей базы и простой разбор полей.
"""

from portal.config import get_settings
from portal.integrations.rag.http_client import HttpRagClient

_http_client: HttpRagClient | None = None


def get_http_rag() -> HttpRagClient | None:
    global _http_client
    settings = get_settings()
    if settings.rag_mode != "http" or not settings.rag_url:
        return None
    if _http_client is None:
        _http_client = HttpRagClient(settings.rag_url, settings.rag_api_key)
    return _http_client
