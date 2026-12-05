"""Итилиум: создание заявок, статусы, исполнитель, комментарии.

Способ интеграции не известен, поэтому есть интерфейс и две реализации:
- StubItiliumClient - заглушка: хранит заявки в своей таблице и сама двигает их по статусам;
- HttpItiliumClient - место для настоящего API, подключается на этапе 9.
"""

from portal.config import get_settings
from portal.domain.itilium import ItiliumClient
from portal.integrations.itilium.http_client import HttpItiliumClient
from portal.integrations.itilium.stub_client import StubItiliumClient

_client: ItiliumClient | None = None


def get_itilium() -> ItiliumClient:
    global _client
    if _client is None:
        settings = get_settings()
        if settings.itilium_mode == "http":
            _client = HttpItiliumClient(settings.itilium_url, settings.itilium_token)
        else:
            _client = StubItiliumClient()
    return _client


def set_itilium(client: ItiliumClient | None) -> None:
    global _client
    _client = client
