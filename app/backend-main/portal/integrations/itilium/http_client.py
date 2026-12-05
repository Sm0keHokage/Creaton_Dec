from datetime import datetime

from portal.domain.itilium import ItiliumTicket, ItiliumTicketIn


class HttpItiliumClient:
    """Настоящий клиент Итилиума. Подключается, когда будет известен API."""

    def __init__(self, base_url: str, token: str):
        self.base_url = base_url
        self.token = token

    async def create_ticket(self, data: ItiliumTicketIn) -> ItiliumTicket:
        raise NotImplementedError("API Итилиума не подключён: ITILIUM_MODE=stub")

    async def get_ticket(self, itilium_id: str) -> ItiliumTicket | None:
        raise NotImplementedError("API Итилиума не подключён: ITILIUM_MODE=stub")

    async def get_changes(self, since: datetime) -> list[ItiliumTicket]:
        raise NotImplementedError("API Итилиума не подключён: ITILIUM_MODE=stub")

    async def add_comment(self, itilium_id: str, author_login: str, text: str) -> ItiliumTicket | None:
        raise NotImplementedError("API Итилиума не подключён: ITILIUM_MODE=stub")
