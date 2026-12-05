import asyncio
import json
import logging
from typing import AsyncGenerator, List, Optional, Tuple

from curl_cffi.requests import AsyncSession

from app.gateways.base import BaseLLMGateway
from app.gateways.base import StreamResult
from app.gateways.retry import with_retry
from app.schema import (
    LLMProvider,
    Message,
    MessageRole,
    ResponseFormat,
    ResponseFormatType,
    UsageInfo,
)
from app.exceptions import GatewayError, GatewayTimeoutError, GatewayRateLimitError

logger = logging.getLogger(__name__)


# curl_cffi притворяется Chrome, чтобы Google не отбивал запросы по TLS-отпечатку
class GeminiGateway(BaseLLMGateway):
    provider = LLMProvider.GEMINI
    MAX_TEMPERATURE = 2.0

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._curl_session: Optional[AsyncSession] = None
        self._curl_session_lock = asyncio.Lock()

    @staticmethod
    def _parse_data_url(url: str) -> Tuple[str, Optional[str]]:
        # data:<mime>;base64,<data> -> (mime, data)
        if not url.startswith("data:") or ";base64," not in url:
            return "application/octet-stream", None
        header, data = url.split(",", 1)
        mime_type = header[len("data:"):].split(";")[0] or "application/octet-stream"
        return mime_type, data

    @classmethod
    def _to_gemini_parts(cls, content) -> List[dict]:
        if isinstance(content, str):
            return [{"text": content}]
        parts = []
        for part in content:
            part_type = part.get("type")
            if part_type == "text":
                parts.append({"text": part.get("text", "")})
            elif part_type == "image_url":
                url = part.get("image_url", {}).get("url", "")
                mime_type, data = cls._parse_data_url(url)
                if data:
                    parts.append({"inlineData": {"mimeType": mime_type, "data": data}})
        return parts

    @staticmethod
    def _extract_text(content) -> str:
        if isinstance(content, str):
            return content
        return "\n".join(
            part.get("text", "") for part in content if part.get("type") == "text"
        )

    def _to_gemini_format(
        self, messages: List[Message]
    ) -> Tuple[Optional[str], List[dict]]:
        system_instruction = None
        contents = []
        for msg in messages:
            if msg.role == MessageRole.SYSTEM:
                # в system_instruction можно передать только текст
                system_instruction = self._extract_text(msg.content)
            elif msg.role == MessageRole.USER:
                contents.append({
                    "role": "user",
                    "parts": self._to_gemini_parts(msg.content)
                })
            elif msg.role == MessageRole.ASSISTANT:
                contents.append({
                    "role": "model",
                    "parts": self._to_gemini_parts(msg.content)
                })
        return system_instruction, contents

    @staticmethod
    def _resolve_thinking_budget(model: str, disable_thinking: bool = False) -> Optional[int]:
        # у pro-моделей рассуждения не выключаются, на thinkingBudget=0 они отвечают 400
        if disable_thinking and "pro" not in model:
            return 0
        return None

    def _build_payload(
        self,
        messages: List[Message],
        temperature: float,
        max_tokens: Optional[int],
        thinking_budget: Optional[int] = None,
        response_format: Optional[ResponseFormat] = None,
    ) -> dict:
        system_instruction, contents = self._to_gemini_format(messages)
        payload = {
            "contents": contents,
            "generationConfig": {"temperature": temperature},
        }
        if system_instruction:
            payload["system_instruction"] = {
                "parts": [{"text": system_instruction}]
            }
        if max_tokens:
            payload["generationConfig"]["maxOutputTokens"] = max_tokens
        if thinking_budget is not None:
            payload["generationConfig"]["thinkingConfig"] = {
                "thinkingBudget": thinking_budget
            }
        if response_format is not None and not response_format.is_text:
            payload["generationConfig"]["responseMimeType"] = "application/json"
            if response_format.type == ResponseFormatType.JSON_SCHEMA:
                # Gemini понимает не всю JSON Schema, на незнакомые ключи будет 400
                payload["generationConfig"]["responseJsonSchema"] = (
                    response_format.json_schema.schema_
                )
        return payload

    async def _get_curl_session(self) -> AsyncSession:
        async with self._curl_session_lock:
            if self._curl_session is None:
                proxies = None
                if self.use_proxy:
                    proxies = {
                        "https": self.proxy_url,
                        "http": self.proxy_url,
                    }
                    logger.info(
                        f"[GEMINI] curl_cffi session with proxy: {self.proxy_url}"
                    )
                else:
                    logger.info("[GEMINI] curl_cffi session without proxy")

                self._curl_session = AsyncSession(
                    impersonate="chrome120",
                    proxies=proxies,
                    timeout=self.timeout,
                    verify=True,
                )
        return self._curl_session

    @with_retry(max_attempts=3, min_wait=1.0, max_wait=8.0)
    async def complete(
        self,
        messages: List[Message],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> Tuple[str, UsageInfo, str]:
        resolved_model = self._resolve_model(model)
        safe_temp = self._clamp_temperature(temperature)
        payload = self._build_payload(
            messages,
            safe_temp,
            max_tokens,
            thinking_budget=self._resolve_thinking_budget(
                resolved_model,
                bool(kwargs.get("disable_thinking", False)),
            ),
            response_format=kwargs.get("response_format"),
        )

        url = f"{self.base_url}/models/{resolved_model}:generateContent"

        logger.info(
            f"[GEMINI] complete via {'proxy' if self.use_proxy else 'direct'} "
            f"| model={resolved_model}"
        )

        try:
            session = await self._get_curl_session()
            response = await session.post(
                url,
                json=payload,
                headers={"X-Goog-Api-Key": self.api_key},
                timeout=self.timeout,
            )

            if response.status_code == 429:
                raise GatewayRateLimitError(
                    "Gemini rate limit exceeded",
                    provider=self.provider,
                    status_code=429
                )
            if response.status_code >= 400:
                raise GatewayError(
                    f"Gemini error {response.status_code}: {response.text}",
                    provider=self.provider,
                    status_code=response.status_code
                )

            data = response.json()
            content = data["candidates"][0]["content"]["parts"][0]["text"]
            raw_usage = data.get("usageMetadata", {})
            usage = UsageInfo(
                prompt_tokens=raw_usage.get("promptTokenCount", 0),
                completion_tokens=raw_usage.get("candidatesTokenCount", 0),
                total_tokens=raw_usage.get("totalTokenCount", 0),
            )
            return content, usage, resolved_model

        except (GatewayError, GatewayRateLimitError):
            raise
        except Exception as e:
            logger.error(f"[GEMINI] Request failed: {type(e).__name__}: {e}")
            raise GatewayTimeoutError(
                f"Gemini request failed: {e}",
                provider=self.provider
            )

    async def stream(
        self,
        messages: List[Message],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> AsyncGenerator[StreamResult, None]:
        resolved_model = self._resolve_model(model)
        safe_temp = self._clamp_temperature(temperature)
        payload = self._build_payload(
            messages,
            safe_temp,
            max_tokens,
            thinking_budget=self._resolve_thinking_budget(
                resolved_model,
                bool(kwargs.get("disable_thinking", False)),
            ),
            response_format=kwargs.get("response_format"),
        )

        url = f"{self.base_url}/models/{resolved_model}:streamGenerateContent?alt=sse"

        logger.info(f"[GEMINI] stream | model={resolved_model}")

        last_usage_meta: dict = {}

        try:
            session = await self._get_curl_session()
            async with session.stream(
                "POST",
                url,
                json=payload,
                headers={"X-Goog-Api-Key": self.api_key},
                timeout=self.stream_timeout,
            ) as response:
                if response.status_code >= 400:
                    text = await response.aread()
                    raise GatewayError(
                        f"Gemini stream error {response.status_code}: {text}",
                        provider=self.provider,
                        status_code=response.status_code
                    )

                last_usage: Optional[UsageInfo] = None
                async for raw_line in response.aiter_lines():
                    line = raw_line.strip()
                    if not line.startswith("data: "):
                        continue
                    try:
                        data = json.loads(line[6:])
                        if "usageMetadata" in data:
                            last_usage_meta = data["usageMetadata"]
                        delta = (
                            data.get("candidates", [{}])[0]
                            .get("content", {})
                            .get("parts", [{}])[0]
                            .get("text", "")
                        )
                        if delta:
                            yield StreamResult(content=delta)
                        raw_usage = data.get("usageMetadata")
                        if raw_usage:
                            last_usage = UsageInfo(
                                prompt_tokens=raw_usage.get("promptTokenCount", 0),
                                completion_tokens=raw_usage.get("candidatesTokenCount", 0),
                                total_tokens=raw_usage.get("totalTokenCount", 0),
                            )
                    except (json.JSONDecodeError, KeyError):
                        continue
                if last_usage:
                    yield StreamResult(content="", usage=last_usage)

        except GatewayError:
            raise
        except Exception as e:
            logger.error(f"[GEMINI] Stream failed: {type(e).__name__}: {e}")
            raise GatewayError(
                f"Gemini stream failed: {e}",
                provider=self.provider
            )

        if last_usage_meta:
            self._last_usage = UsageInfo(
                prompt_tokens=last_usage_meta.get("promptTokenCount", 0),
                completion_tokens=last_usage_meta.get("candidatesTokenCount", 0),
                total_tokens=last_usage_meta.get("totalTokenCount", 0),
            )

    async def health_check(self) -> Tuple[bool, Optional[str]]:
        try:
            url = f"{self.base_url}/models"
            session = await self._get_curl_session()
            response = await session.get(url, headers={"X-Goog-Api-Key": self.api_key}, timeout=10)
            if response.status_code == 200:
                return True, None
            return False, f"Status: {response.status_code}: {response.text}"
        except Exception as e:
            return False, str(e)

    async def close(self):
        if self._curl_session is not None:
            await self._curl_session.close()
            self._curl_session = None
        await super().close()
