import httpx

from portal.domain.rag import AssistRequest, AssistResult
from portal.domain.search import Hit


class HttpRagClient:
    """POST {RAG_URL}/search и /assist. Таймауты задаются вызывающим кодом."""

    def __init__(self, base_url: str, api_key: str = ""):
        headers = {"X-API-Key": api_key} if api_key else {}
        self.client = httpx.AsyncClient(base_url=base_url.rstrip("/"), headers=headers, timeout=10.0)

    async def search(self, query: str, limit: int, prefix: bool = False) -> list[Hit]:
        response = await self.client.post("/search", json={"query": query, "top_k": limit, "prefix": prefix})
        response.raise_for_status()
        return [
            Hit(
                service_id=int(item["service_id"]),
                relevance=float(item["relevance"]),
                exact=bool(item.get("exact", False)),
                matched_term=item.get("matched_term"),
            )
            for item in response.json().get("results", [])
        ]

    async def assist(self, request: AssistRequest) -> AssistResult:
        response = await self.client.post(
            "/assist",
            json={
                "message": request.message,
                "history": request.history,
                "auto_fields": request.auto_fields,
                "draft": request.draft,
                "business_unit": request.business_unit,
            },
        )
        response.raise_for_status()
        data = response.json()
        return AssistResult(
            kind=data.get("kind", "not_found"),
            service_id=data.get("service_id"),
            fields=data.get("fields") or {},
            missing_fields=data.get("missing_fields") or [],
            question=data.get("question"),
            awaiting_field=data.get("awaiting_field"),
            answer=data.get("answer"),
            source=data.get("source"),
            suggested_category_id=data.get("suggested_category_id"),
        )
