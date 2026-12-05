import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class LLMProvider(StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    LOCAL_RAG = "local_rag"
    AUTO = "auto"


class MessageRole(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


class Priority(StrEnum):
    SPEED = "speed"
    QUALITY = "quality"
    COST = "cost"
    BALANCED = "balanced"


class Message(BaseModel):
    role: MessageRole
    # строка или части в формате OpenAI: [{"type": "text", ...}, {"type": "image_url", ...}]
    content: Union[str, List[Dict[str, Any]]]



class ResponseFormatType(StrEnum):
    TEXT = "text"
    JSON_OBJECT = "json_object"
    JSON_SCHEMA = "json_schema"


class JsonSchemaFormat(BaseModel):
    # schema_ с алиасом, чтобы не перекрывать BaseModel.schema()
    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(
        default="response", min_length=1, max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    schema_: Dict[str, Any] = Field(alias="schema")
    strict: bool = True


class ResponseFormat(BaseModel):
    """Формат ответа в стиле OpenAI. Anthropic его не поддерживает."""
    type: ResponseFormatType = ResponseFormatType.TEXT
    json_schema: Optional[JsonSchemaFormat] = None

    @model_validator(mode="after")
    def _check_schema_presence(self) -> "ResponseFormat":
        if self.type == ResponseFormatType.JSON_SCHEMA and self.json_schema is None:
            raise ValueError("json_schema is required when type is 'json_schema'")
        if self.type != ResponseFormatType.JSON_SCHEMA and self.json_schema is not None:
            raise ValueError("json_schema is allowed only when type is 'json_schema'")
        return self

    @property
    def is_text(self) -> bool:
        return self.type == ResponseFormatType.TEXT

    def to_openai(self) -> Optional[Dict[str, Any]]:
        if self.type == ResponseFormatType.JSON_OBJECT:
            return {"type": "json_object"}
        if self.type == ResponseFormatType.JSON_SCHEMA:
            return {
                "type": "json_schema",
                "json_schema": {
                    "name": self.json_schema.name,
                    "schema": self.json_schema.schema_,
                    "strict": self.json_schema.strict,
                },
            }
        return None


class LLMRequest(BaseModel):
    messages: List[Message] = Field(min_length=1)

    # Маршрутизация
    provider: LLMProvider = LLMProvider.AUTO
    model: Optional[str] = None
    priority: Priority = Priority.BALANCED

    # Параметры генерации
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: Optional[int] = Field(default=None, gt=0)
    stream: bool = False
    response_format: Optional[ResponseFormat] = None
    disable_thinking: bool = Field(
        default=False,
        description="Отключить рассуждения у reasoning-моделей (Qwen3, Gemini Flash)",
    )

    # Промпт из БД
    prompt_id: Optional[uuid.UUID] = None
    # можно передавать списки и словари, в шаблоне по ним работает {% for %}
    prompt_variables: Optional[Dict[str, Any]] = None

    # Мета
    source: Optional[str] = Field(
        default=None,
        description="Источник запроса: portal, rag-service и т. п."
    )
    request_id: Optional[str] = Field(
        default=None,
        description="Внешний ID для трассировки"
    )



class UsageInfo(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


MAX_EMBEDDING_INPUTS = 64
MAX_EMBEDDING_CHARS = 8000


class EmbeddingInputType(StrEnum):
    QUERY = "query"
    DOCUMENT = "document"


class EmbeddingRequest(BaseModel):
    input: List[str] = Field(min_length=1, max_length=MAX_EMBEDDING_INPUTS)
    input_type: EmbeddingInputType = Field(
        default=EmbeddingInputType.DOCUMENT,
        description="query - запрос сотрудника, document - карточка услуги, пример или статья",
    )
    # Векторы считает только локальная модель: provider указывается явно, переключения на другой
    # провайдер нет, и тексты сотрудников не уходят во внешние API (ИИ-10)
    provider: LLMProvider = LLMProvider.LOCAL_RAG
    model: Optional[str] = None
    source: Optional[str] = Field(default=None, description="Источник запроса: portal и т. п.")
    request_id: Optional[str] = Field(default=None, description="Внешний ID для трассировки")

    @field_validator("input")
    @classmethod
    def _check_texts(cls, texts: List[str]) -> List[str]:
        for text in texts:
            if not text.strip():
                raise ValueError("empty text")
            if len(text) > MAX_EMBEDDING_CHARS:
                raise ValueError(f"text longer than {MAX_EMBEDDING_CHARS} characters")
        return texts

    @field_validator("provider")
    @classmethod
    def _no_auto(cls, provider: LLMProvider) -> LLMProvider:
        if provider == LLMProvider.AUTO:
            raise ValueError("embeddings need an explicit provider: vectors of one index come from one model")
        return provider


class EmbeddingResponse(BaseModel):
    # Векторы нормированы к длине 1: косинусная близость - скалярное произведение
    embeddings: List[List[float]]
    provider: LLMProvider
    model: str
    dimensions: int
    usage: Optional[UsageInfo] = None
    latency_ms: int
    request_id: Optional[str] = None


class LLMResponse(BaseModel):
    content: str
    provider: LLMProvider
    model: str
    usage: Optional[UsageInfo] = None
    latency_ms: int
    request_id: Optional[str] = None


class StreamChunk(BaseModel):
    delta: str
    provider: LLMProvider
    model: str
    finished: bool = False
    usage: Optional[UsageInfo] = None
    latency_ms: Optional[int] = None
    full_content: Optional[str] = None



class PromptCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=1)
    description: Optional[str] = None
    source: Optional[str] = None
    variables: Optional[List[str]] = Field(
        default=None,
        description="Список переменных: ['name', 'phone']"
    )


class PromptUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    content: Optional[str] = Field(default=None, min_length=1)
    description: Optional[str] = None
    source: Optional[str] = None
    variables: Optional[List[str]] = None


class PromptResponse(BaseModel):
    id: uuid.UUID
    name: str
    content: str
    description: Optional[str]
    source: Optional[str]
    variables: Optional[List[str]]
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}



class ProviderHealth(BaseModel):
    available: bool
    model: str
    base_url: Optional[str] = None
    error: Optional[str] = None
    circuit_state: Optional[str] = None
    embed_model: Optional[str] = None


class HealthResponse(BaseModel):
    status: str
    providers: Dict[str, ProviderHealth]
