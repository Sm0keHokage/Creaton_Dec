from dataclasses import dataclass

from portal.schemas.catalog import ServiceCard


@dataclass
class FrequentItem:
    service: ServiceCard
    count: int
    last_ticket_id: int | None


@dataclass
class Frequent:
    basis: (
        str  # history - по заявкам сотрудника, department - популярное в подразделении, company - в компании
    )
    caption: str
    items: list[FrequentItem]
