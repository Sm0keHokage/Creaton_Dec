from typing import Any

import httpx

from portal.config import get_settings
from portal.exceptions import GatewayError


class GatewayClient:
    """HTTP-клиент ai-gateway: поиск промпта по имени и /api/complete."""

    def __init__(
        self, base_url: str, api_key: str, timeout: float, transport: httpx.AsyncBaseTransport | None = None
    ):
        settings = get_settings()
        self.prompt_name = settings.ai_gateway_prompt_name
        self.prompt_source = settings.ai_gateway_prompt_source
        self.client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"X-API-Key": api_key},
            timeout=timeout,
            transport=transport,
        )
        self._prompt_id: str | None = None

    async def prompt_id(self) -> str:
        if self._prompt_id is None:
            response = await self.client.get("/api/prompts", params={"source": self.prompt_source})
            response.raise_for_status()
            prompt = next((p for p in response.json() if p.get("name") == self.prompt_name), None)
            if prompt is None:
                raise GatewayError(f"в шлюзе нет промпта {self.prompt_name}: запустите upsert-prompt")
            self._prompt_id = str(prompt["id"])
        return self._prompt_id

    async def complete(self, body: dict[str, Any]) -> dict[str, Any]:
        response = await self.client.post("/api/complete", json=body)
        if response.status_code == 422 and self._prompt_id:
            # Промпт могли пересоздать: забываем id и пробуем один раз заново
            self._prompt_id = None
            body = {**body, "prompt_id": await self.prompt_id()}
            response = await self.client.post("/api/complete", json=body)
        if response.status_code >= 400:
            raise GatewayError(f"шлюз ответил {response.status_code}: {response.text[:300]}")
        return response.json()

    async def embed(
        self, texts: list[str], input_type: str = "document", model: str | None = None
    ) -> tuple[list[list[float]], str]:
        """Векторы только локальной модели: шлюз не пускает внешних провайдеров в /api/embeddings."""
        body: dict[str, Any] = {
            "input": texts,
            "input_type": input_type,
            "provider": "local_rag",
            "source": "portal",
        }
        if model:
            body["model"] = model
        response = await self.client.post("/api/embeddings", json=body)
        if response.status_code >= 400:
            raise GatewayError(f"шлюз ответил {response.status_code}: {response.text[:300]}")
        data = response.json()
        vectors = data.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise GatewayError("шлюз вернул неверное число векторов")
        return vectors, str(data.get("model") or model or "")

    async def health(self) -> dict[str, Any]:
        response = await self.client.get("/api/health")
        response.raise_for_status()
        return response.json()
