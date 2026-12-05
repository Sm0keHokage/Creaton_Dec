"""Источник оргструктуры: сотрудники, подразделения, руководители, роли.

Источник не подтверждён. Пока - импорт из CSV (CsvOrgSource),
место для AD / HR-системы - AdOrgSource.
"""

from portal.config import get_settings
from portal.domain.orgsource import OrgSource
from portal.integrations.orgsource.ad_source import AdOrgSource
from portal.integrations.orgsource.csv_source import CsvOrgSource


def get_org_source() -> OrgSource:
    settings = get_settings()
    if settings.org_source == "ad":
        return AdOrgSource()
    return CsvOrgSource(settings.org_csv_dir)
