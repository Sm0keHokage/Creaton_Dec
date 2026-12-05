from portal.domain.itilium import ItiliumTicket
from portal.models import ItiliumStubTicket


def _to_ticket(row: ItiliumStubTicket, comment: str | None = None) -> ItiliumTicket:
    return ItiliumTicket(
        itilium_id=str(row.id),
        number=row.number,
        status=row.status,
        due_at=row.due_at,
        updated_at=row.updated_at,
        executor_login=row.executor_login,
        executor_name=row.executor_name,
        category_code=row.category_code,
        comment=comment,
    )
