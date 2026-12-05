from dataclasses import dataclass, field

from portal.models import Employee
from portal.schemas.recognition import ReasonOut


@dataclass
class CheckResult:
    ok: bool
    recipient: Employee | None
    reasons: list[ReasonOut]
    blocked: str | None
    errors: dict[str, str] = field(default_factory=dict)
    remaining: int = 0
    source: str = "profile"
    ticket_id: int | None = None
    coffee_pair_id: int | None = None
