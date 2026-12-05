from enum import StrEnum
from typing import Optional, List
from pydantic import Field, SecretStr, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ThinkingControl(StrEnum):
    # vLLM/SGLang понимают chat_template_kwargs, Ollama - только reasoning_effort
    CHAT_TEMPLATE_KWARGS = "chat_template_kwargs"
    REASONING_EFFORT = "reasoning_effort"
    NONE = "none"


class AdminSettings(BaseSettings):
    USERNAME: str = Field(default="admin", alias="ADMIN_USERNAME")
    PASSWORD: SecretStr = Field(alias="ADMIN_PASSWORD")
    SECRET_TOKEN: str = Field(alias="ADMIN_SECRET_TOKEN")
    SESSION_TTL: int = Field(default=86400, alias="ADMIN_SESSION_TTL")
    COOKIE_SECURE: bool = Field(default=False, alias="ADMIN_COOKIE_SECURE")
    COOKIE_SAMESITE: str = Field(default="lax", alias="ADMIN_COOKIE_SAMESITE")


class DatabaseSettings(BaseSettings):
    HOST: str = Field(alias="DB_HOST")
    PORT: int = Field(default=5432, alias="DB_PORT")
    NAME: str = Field(alias="DB_NAME")
    USER: str = Field(alias="DB_USER")
    PASSWORD: SecretStr = Field(alias="DB_PASSWORD")

    @computed_field
    def async_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.USER}:"
            f"{self.PASSWORD.get_secret_value()}"
            f"@{self.HOST}:{self.PORT}/{self.NAME}"
        )


class ProxySettings(BaseSettings):
    ENABLED: bool = Field(default=False, alias="PROXY_ENABLED")
    URL: str = Field(
        default="socks5://xray:10808",
        alias="PROXY_URL"
    )


class OpenAISettings(BaseSettings):
    API_KEY: Optional[SecretStr] = Field(default=None, alias="OPENAI_API_KEY")
    DEFAULT_MODEL: str = Field(
        default="gpt-4o-mini", alias="OPENAI_DEFAULT_MODEL"
    )
    BASE_URL: str = Field(
        default="https://api.openai.com/v1", alias="OPENAI_BASE_URL"
    )


class AnthropicSettings(BaseSettings):
    API_KEY: Optional[SecretStr] = Field(
        default=None, alias="ANTHROPIC_API_KEY"
    )
    DEFAULT_MODEL: str = Field(
        default="claude-3-5-haiku-20241022",
        alias="ANTHROPIC_DEFAULT_MODEL"
    )
    BASE_URL: str = Field(
        default="https://api.anthropic.com/v1",
        alias="ANTHROPIC_BASE_URL"
    )


class GeminiSettings(BaseSettings):
    API_KEY: Optional[SecretStr] = Field(
        default=None, alias="GEMINI_API_KEY"
    )
    DEFAULT_MODEL: str = Field(
        default="gemini-2.5-flash", alias="GEMINI_DEFAULT_MODEL"
    )
    BASE_URL: str = Field(
        default="https://generativelanguage.googleapis.com/v1beta",
        alias="GEMINI_BASE_URL"
    )


class LocalRagSettings(BaseSettings):
    # Ollama с моделью ассистента. Таймауты маленькие специально: если машина
    # с моделью выключена, ошибка должна прийти за пару секунд, а не через минуту.
    BASE_URL: Optional[str] = Field(default=None, alias="LOCAL_RAG_BASE_URL")
    API_KEY: Optional[SecretStr] = Field(default=None, alias="LOCAL_RAG_API_KEY")
    DEFAULT_MODEL: str = Field(
        default="qwen3:4b-instruct-2507-q4_K_M", alias="LOCAL_RAG_DEFAULT_MODEL"
    )
    TIMEOUT_SECONDS: int = Field(default=30, ge=1, alias="LOCAL_RAG_TIMEOUT_SECONDS")
    CONNECT_TIMEOUT_SECONDS: float = Field(
        default=3.0, gt=0, alias="LOCAL_RAG_CONNECT_TIMEOUT_SECONDS"
    )
    MAX_ATTEMPTS: int = Field(default=1, ge=1, le=5, alias="LOCAL_RAG_MAX_ATTEMPTS")
    THINKING_CONTROL: ThinkingControl = Field(
        default=ThinkingControl.REASONING_EFFORT, alias="LOCAL_RAG_THINKING_CONTROL"
    )
    # ставит local_rag первым для provider=auto. Запросы с ПДн всё равно
    # шлём с явным provider=local_rag, тогда в облако они не уйдут
    IN_AUTO: bool = Field(default=False, alias="LOCAL_RAG_IN_AUTO")
    # Векторы для поиска портала (ИИ-2, ИИ-15) - /api/embeddings. Модель на той же Ollama
    # (bge-m3) или на отдельном OpenAI-совместимом сервере (TEI, vLLM) по EMBED_BASE_URL.
    # Пусто - эндпоинт отвечает 400, портал ищет без векторов
    EMBED_MODEL: Optional[str] = Field(default=None, alias="LOCAL_RAG_EMBED_MODEL")
    EMBED_BASE_URL: Optional[str] = Field(default=None, alias="LOCAL_RAG_EMBED_BASE_URL")
    EMBED_TIMEOUT_SECONDS: float = Field(default=10.0, gt=0, alias="LOCAL_RAG_EMBED_TIMEOUT_SECONDS")
    # e5 ждёт «query: » у запроса и «passage: » у документа, bge-m3 - без префиксов
    EMBED_QUERY_PREFIX: str = Field(default="", alias="LOCAL_RAG_EMBED_QUERY_PREFIX")
    EMBED_DOCUMENT_PREFIX: str = Field(default="", alias="LOCAL_RAG_EMBED_DOCUMENT_PREFIX")


class Settings(BaseSettings):
    ENVIRONMENT: str = Field(default="local", alias="ENVIRONMENT")
    SERVICE_HOST: str = Field(default="0.0.0.0")
    SERVICE_PORT: int = Field(default=8100)
    DEBUG: bool = Field(default=False)
    LOG_LEVEL: str = Field(default="INFO")

    AUTH_ENABLED: bool = Field(default=True, alias="AUTH_ENABLED")

    REQUEST_TIMEOUT_SECONDS: int = Field(default=60)
    STREAM_TIMEOUT_SECONDS: int = Field(default=120)

    ALLOWED_API_KEYS_STR: str = Field(
        default="", alias="ALLOWED_API_KEYS"
    )
    ALLOWED_ORIGINS_STR: str = Field(default="*", alias="ALLOWED_ORIGINS")

    RATE_LIMIT_ENABLED: bool = Field(default=True, alias="RATE_LIMIT_ENABLED")
    RATE_LIMIT_PER_MINUTE: int = Field(default=120, alias="RATE_LIMIT_PER_MINUTE")
    RATE_LIMIT_BACKEND: str = Field(default="memory", alias="RATE_LIMIT_BACKEND")
    REDIS_URL: str = Field(default="redis://redis:6379/0", alias="REDIS_URL")
    RATE_LIMIT_REDIS_FAILURE_MODE: str = Field(
        default="fail_open",
        alias="RATE_LIMIT_REDIS_FAILURE_MODE",
    )

    CIRCUIT_BREAKER_ENABLED: bool = Field(default=True, alias="CIRCUIT_BREAKER_ENABLED")
    CIRCUIT_BREAKER_FAILURE_THRESHOLD: int = Field(default=5, alias="CIRCUIT_BREAKER_FAILURE_THRESHOLD")
    CIRCUIT_BREAKER_COOLDOWN_SECONDS: int = Field(default=60, alias="CIRCUIT_BREAKER_COOLDOWN_SECONDS")

    METRICS_ENABLED: bool = Field(default=True, alias="METRICS_ENABLED")
    STRUCTURED_LOGS: bool = Field(default=False, alias="STRUCTURED_LOGS")

    ADMIN: AdminSettings = Field(default_factory=AdminSettings)
    PROXY: ProxySettings = Field(default_factory=ProxySettings)
    DATABASE: DatabaseSettings = Field(default_factory=DatabaseSettings)
    OPENAI: OpenAISettings = Field(default_factory=OpenAISettings)
    ANTHROPIC: AnthropicSettings = Field(default_factory=AnthropicSettings)
    GEMINI: GeminiSettings = Field(default_factory=GeminiSettings)
    LOCAL_RAG: LocalRagSettings = Field(default_factory=LocalRagSettings)

    @computed_field
    def ALLOWED_API_KEYS(self) -> List[str]:
        return [
            k.strip()
            for k in self.ALLOWED_API_KEYS_STR.split(",")
            if k.strip()
        ]

    @computed_field
    def ALLOWED_ORIGINS(self) -> List[str]:
        return [
            origin.strip()
            for origin in self.ALLOWED_ORIGINS_STR.split(",")
            if origin.strip()
        ]

    @computed_field
    def IS_PRODUCTION(self) -> bool:
        return self.ENVIRONMENT.lower() in {"prod", "production"}

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


settings = Settings()
