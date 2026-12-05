from dataclasses import dataclass


@dataclass(frozen=True)
class Candidate:
    employee_id: int
    department_id: int | None
    format: str
    priority: bool
