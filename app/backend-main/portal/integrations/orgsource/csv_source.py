import asyncio
import csv
from pathlib import Path

from portal.domain.orgsource import OrgDepartment, OrgEmployee, OrgSnapshot
from portal.integrations.orgsource.parsing import _bool, parse_date


class CsvOrgSource:
    """departments.csv и employees.csv в UTF-8, разделитель - запятая."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)

    async def fetch(self) -> OrgSnapshot:
        return await asyncio.to_thread(self.read)

    def read(self) -> OrgSnapshot:
        departments: list[OrgDepartment] = []
        with open(self.directory / "departments.csv", encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                departments.append(
                    OrgDepartment(
                        code=row["code"].strip(),
                        name=row["name"].strip(),
                        parent_code=row.get("parent_code", "").strip() or None,
                        business_unit=row["business_unit"].strip(),
                        is_finance_function=_bool(row.get("is_finance_function", "")),
                    )
                )
        employees: list[OrgEmployee] = []
        with open(self.directory / "employees.csv", encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                employees.append(
                    OrgEmployee(
                        ad_login=row["ad_login"].strip(),
                        fio=row["fio"].strip(),
                        email=row.get("email", "").strip() or None,
                        phone=row.get("phone", "").strip() or None,
                        position=row.get("position", "").strip() or None,
                        department_code=row.get("department_code", "").strip() or None,
                        manager_login=row.get("manager_login", "").strip() or None,
                        business_unit=row["business_unit"].strip(),
                        site=row.get("site", "").strip() or None,
                        hire_date=parse_date(row.get("hire_date", "")),
                        roles=[r.strip() for r in row.get("roles", "").split(";") if r.strip()],
                    )
                )
        return OrgSnapshot(departments=departments, employees=employees)
