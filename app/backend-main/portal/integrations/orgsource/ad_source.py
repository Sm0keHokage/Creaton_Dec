from portal.domain.orgsource import OrgSnapshot


class AdOrgSource:
    """AD / HR-система. Подключается после ответа по источнику оргструктуры."""

    async def fetch(self) -> OrgSnapshot:
        raise NotImplementedError("Источник оргструктуры не подключён: ORG_SOURCE=csv")
