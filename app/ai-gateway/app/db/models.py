import uuid
from datetime import datetime
from decimal import Decimal
from typing import List, Optional
from sqlalchemy import JSON, String, Text, Integer, ForeignKey, Numeric, DateTime
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.database import Base
from app.db.column_annotations import (
    uuid_pk, int_pk, created_at, updated_at, str_255
)


class RequestLog(Base):
    __tablename__ = "request_log"

    id: Mapped[int_pk]
    source: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("prompt.id", ondelete="SET NULL"),
        nullable=True
    )
    prompt_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("prompt_version.id", ondelete="SET NULL"),
        nullable=True
    )
    api_key_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("api_key.id", ondelete="SET NULL"),
        nullable=True
    )
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    estimated_cost_usd: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(18, 8),
        nullable=True
    )
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    success: Mapped[bool] = mapped_column(default=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    request_id: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True
    )
    is_stream: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[created_at]

    prompt: Mapped[Optional["Prompt"]] = relationship(
        "Prompt", back_populates="logs"
    )
    prompt_version: Mapped[Optional["PromptVersion"]] = relationship(
        "PromptVersion", back_populates="logs"
    )
    api_key: Mapped[Optional["ApiKey"]] = relationship(
        "ApiKey", back_populates="logs"
    )


class Prompt(Base):
    __tablename__ = "prompt"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )
    name: Mapped[str_255]
    content: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True
    )
    source: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True
    )
    variables: Mapped[Optional[List[str]]] = mapped_column(
        JSON, nullable=True
    )
    created_at: Mapped[created_at]
    updated_at: Mapped[updated_at]
    logs: Mapped[List["RequestLog"]] = relationship(
        "RequestLog", back_populates="prompt"
    )
    versions: Mapped[List["PromptVersion"]] = relationship(
        "PromptVersion", back_populates="prompt"
    )


class PromptVersion(Base):
    __tablename__ = "prompt_version"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    prompt_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("prompt.id", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="draft")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    variables: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[created_at]

    prompt: Mapped["Prompt"] = relationship(
        "Prompt", back_populates="versions"
    )
    logs: Mapped[List["RequestLog"]] = relationship(
        "RequestLog", back_populates="prompt_version"
    )


class ApiKey(Base):
    __tablename__ = "api_key"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    name: Mapped[str_255]
    owner: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    source: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    key_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    created_at: Mapped[created_at]
    last_used_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    revoked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    logs: Mapped[List["RequestLog"]] = relationship(
        "RequestLog", back_populates="api_key"
    )


class ModelPricing(Base):
    __tablename__ = "model_pricing"

    id: Mapped[int_pk]
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    input_per_1k_usd: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    output_per_1k_usd: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    created_at: Mapped[created_at]
    updated_at: Mapped[updated_at]


class ChatSession(Base):
    __tablename__ = "chat_session"

    id: Mapped[uuid_pk]
    title: Mapped[str] = mapped_column(String(255), default="Новый чат")
    provider: Mapped[str] = mapped_column(String(50), default="local_rag")
    created_at: Mapped[created_at]
    updated_at: Mapped[updated_at]

    messages: Mapped[List["ChatMessage"]] = relationship(
        "ChatMessage", back_populates="session",
        cascade="all, delete-orphan", order_by="ChatMessage.created_at"
    )


class ChatMessage(Base):
    __tablename__ = "chat_message"

    id: Mapped[uuid_pk]
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("chat_session.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[dict | list | str] = mapped_column(JSON, nullable=False)
    created_at: Mapped[created_at]

    session: Mapped["ChatSession"] = relationship(
        "ChatSession", back_populates="messages"
    )


class AdminAuditLog(Base):
    __tablename__ = "admin_audit_log"

    id: Mapped[int_pk]
    actor: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    entity_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    metadata_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[created_at]
