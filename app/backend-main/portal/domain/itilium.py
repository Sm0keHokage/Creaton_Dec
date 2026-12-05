from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol


@dataclass
class ItiliumTicketIn:
    service_code: str | None
    service_name: str
    category_code: str | None
    employee_login: str
    employee_fio: str
    business_unit: str
    site: str | None
    sla_days: int
    fields: dict[str, Any] = field(default_factory=dict)
    description: str | None = None
    urgency: str = "normal"
    is_free_form: bool = False
    attachments: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ItiliumTicket:
    itilium_id: str
    number: str
    status: str
    due_at: datetime | None
    updated_at: datetime
    executor_login: str | None = None
    executor_name: str | None = None
    category_code: str | None = None
    comment: str | None = None


class ItiliumClient(Protocol):
    async def create_ticket(self, data: ItiliumTicketIn) -> ItiliumTicket: ...

    async def get_ticket(self, itilium_id: str) -> ItiliumTicket | None: ...

    async def get_changes(self, since: datetime) -> list[ItiliumTicket]: ...

    async def add_comment(
        self, itilium_id: str, author_login: str, text: str, attachments: list[dict[str, Any]] | None = None
    ) -> ItiliumTicket | None: ...
