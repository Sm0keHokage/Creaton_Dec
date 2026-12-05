from dataclasses import dataclass


@dataclass(frozen=True)
class Candidate:
    employee_id: int
    department_id: int | None
    format: str
    priority: bool
    # Площадка в нижнем регистре: очную пару составляем только на одной
    site: str | None = None
