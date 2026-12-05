from abc import ABC, abstractmethod
from dataclasses import dataclass
import asyncio
import logging
import aiohttp
from typing import AsyncGenerator, Dict, List, Optional, Tuple
from app.exceptions import ProviderNotConfiguredError
from app.schema import LLMProvider, Message, UsageInfo

logger = logging.getLogger(__name__)


@dataclass
class StreamResult:
    content: str
    usage: Optional[UsageInfo] = None


def _build_connector(use_proxy: bool, proxy_url: str) -> aiohttp.BaseConnector:
    if use_proxy:
        try:
            from aiohttp_socks import ProxyConnector
            logger.info(f"[PROXY] Creating connector via {proxy_url} (remote DNS)")
            return ProxyConnector.from_url(
                proxy_url,
                rdns=True,  # DNS резолвит прокси
                limit=100,
                limit_per_host=30,
                ttl_dns_cache=300,
                ssl=False,
            )
        except ImportError:
            logger.error(
                "[PROXY] aiohttp-socks not installed! "
                "Run: pip install aiohttp-socks"
            )
            raise

    logger.info("[PROXY] Direct connection (no proxy)")
    return aiohttp.TCPConnector(
        limit=100,
        limit_per_host=30,
        ttl_dns_cache=300,
    )


class BaseLLMGateway(ABC):
    provider: LLMProvider
    default_model: str
    # модель эмбеддингов; у внешних провайдеров её нет - векторы считаются только локально (ИИ-10)
    embed_model: Optional[str] = None
    MAX_TEMPERATURE: float = 2.0

    def __init__(
            self,
            api_key: str,
            base_url: str,
            default_model: str,
            timeout: int = 60,
            stream_timeout: int = 120,
            use_proxy: bool = False,
            proxy_url: str = "socks5://xray:10808",
            connect_timeout: float = 15,
    ):
        self.api_key = api_key
        self.base_url = base_url
        self.default_model = default_model
        self.timeout = timeout
        self.stream_timeout = stream_timeout
        self.connect_timeout = connect_timeout
        self.use_proxy = use_proxy
        self.proxy_url = proxy_url
        self._session: Optional[aiohttp.ClientSession] = None
        self._session_lock = asyncio.Lock()

    async def get_session(self) -> aiohttp.ClientSession:
        async with self._session_lock:
            if self._session is None or self._session.closed:
                connector = _build_connector(self.use_proxy, self.proxy_url)
                logger.info(
                    f"[{self.provider}] Session: proxy={self.use_proxy}, "
                    f"url={self.proxy_url if self.use_proxy else 'direct'}"
                )
                self._session = aiohttp.ClientSession(
                    connector=connector,
                    timeout=aiohttp.ClientTimeout(
                        total=self.timeout,
                        connect=self.connect_timeout,
                    ),
                )
        return self._session

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None

    def _clamp_temperature(self, temperature: float) -> float:
        clamped = min(temperature, self.MAX_TEMPERATURE)
        if clamped != temperature:
            logger.warning(
                f"[{self.provider}] Temperature {temperature} "
                f"clamped to {clamped}"
            )
        return clamped

    def _resolve_model(self, model: Optional[str]) -> str:
        return model or self.default_model

    def _format_messages(self, messages: List[Message]) -> List[Dict]:
        return [
            {"role": m.role.value, "content": m.content}
            for m in messages
        ]

    async def complete_multimodal(
            self,
            messages: List[Dict],
            model: Optional[str] = None,
            temperature: float = 0.7,
            max_tokens: Optional[int] = None,
            disable_thinking: bool = False,
    ) -> Tuple[str, UsageInfo, str]:
        # сообщения приходят в формате OpenAI, как их собирает чат в админке
        message_models = [
            Message(role=message["role"], content=message["content"])
            for message in messages
        ]
        return await self.complete(
            message_models,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            disable_thinking=disable_thinking,
        )

    @abstractmethod
    async def complete(
            self,
            messages: List[Message],
            model: Optional[str] = None,
            temperature: float = 0.7,
            max_tokens: Optional[int] = None,
            **kwargs,
    ) -> Tuple[str, UsageInfo, str]:
        ...

    @abstractmethod
    async def stream(
            self,
            messages: List[Message],
            model: Optional[str] = None,
            temperature: float = 0.7,
            max_tokens: Optional[int] = None,
            **kwargs,
    ) -> AsyncGenerator[StreamResult, None]:
        ...

    @abstractmethod
    async def health_check(self) -> Tuple[bool, Optional[str]]:
        ...

    async def embed(
            self,
            texts: List[str],
            model: Optional[str] = None,
            input_type: str = "document",
    ) -> Tuple[List[List[float]], UsageInfo, str]:
        raise ProviderNotConfiguredError(f"Provider {self.provider} does not compute embeddings")
