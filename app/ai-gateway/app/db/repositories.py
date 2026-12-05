import uuid
from datetime import datetime, timezone
from typing import List, Optional, Any, Dict
from sqlalchemy import func, select, delete, update
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.models import (
    AdminAuditLog,
    ApiKey,
    ChatMessage,
    ChatSession,
    ModelPricing,
    Prompt,
    PromptVersion,
    RequestLog,
)
from app.schema import PromptCreate, PromptUpdate


class PromptRepository:

    @classmethod
    async def create(
        cls, session: AsyncSession, data: PromptCreate
    ) -> Prompt:
        prompt = Prompt(**data.model_dump())
        session.add(prompt)
        await session.flush()
        await session.refresh(prompt)
        await PromptVersionRepository.create_from_prompt(
            session,
            prompt,
            status="published",
        )
        return prompt

    @classmethod
    async def get_by_id(
        cls, session: AsyncSession, prompt_id: uuid.UUID
    ) -> Optional[Prompt]:
        result = await session.execute(
            select(Prompt).where(Prompt.id == prompt_id)
        )
        return result.scalar_one_or_none()

    @classmethod
    async def get_all(
        cls,
        session: AsyncSession,
        source: Optional[str] = None
    ) -> List[Prompt]:
        query = select(Prompt)
        if source:
            query = query.where(Prompt.source == source)
        result = await session.execute(query)
        return list(result.scalars().all())

    @classmethod
    async def update(
        cls,
        session: AsyncSession,
        prompt_id: uuid.UUID,
        data: PromptUpdate
    ) -> Optional[Prompt]:
        prompt = await cls.get_by_id(session, prompt_id)
        if not prompt:
            return None
        update_data = data.model_dump(exclude_none=True)
        for key, value in update_data.items():
            setattr(prompt, key, value)
        await session.flush()
        await session.refresh(prompt)
        await PromptVersionRepository.create_from_prompt(
            session,
            prompt,
            status="published",
        )
        return prompt

    @classmethod
    async def delete(
        cls, session: AsyncSession, prompt_id: uuid.UUID
    ) -> bool:
        result = await session.execute(
            delete(Prompt).where(Prompt.id == prompt_id)
        )
        return result.rowcount > 0


class RequestLogRepository:

    @classmethod
    async def create(
        cls, session: AsyncSession, data: Dict[str, Any]
    ) -> RequestLog:
        log = RequestLog(**data)
        session.add(log)
        await session.flush()
        return log


class ApiKeyRepository:

    @classmethod
    async def create(
        cls,
        session: AsyncSession,
        *,
        name: str,
        key_hash: str,
        key_prefix: str,
        owner: Optional[str] = None,
        source: Optional[str] = None,
    ) -> ApiKey:
        api_key = ApiKey(
            name=name,
            owner=owner,
            source=source,
            key_hash=key_hash,
            key_prefix=key_prefix,
        )
        session.add(api_key)
        await session.flush()
        await session.refresh(api_key)
        return api_key

    @classmethod
    async def get_active_by_hash(
        cls, session: AsyncSession, key_hash: str
    ) -> Optional[ApiKey]:
        result = await session.execute(
            select(ApiKey).where(
                ApiKey.key_hash == key_hash,
                ApiKey.is_active == True,
                ApiKey.revoked_at.is_(None),
            )
        )
        return result.scalar_one_or_none()

    @classmethod
    async def mark_used(cls, session: AsyncSession, api_key_id: uuid.UUID) -> None:
        await session.execute(
            update(ApiKey)
            .where(ApiKey.id == api_key_id)
            .values(last_used_at=datetime.now(timezone.utc))
        )

    @classmethod
    async def revoke(cls, session: AsyncSession, api_key_id: uuid.UUID) -> bool:
        result = await session.execute(
            update(ApiKey)
            .where(ApiKey.id == api_key_id)
            .values(is_active=False, revoked_at=datetime.now(timezone.utc))
        )
        return result.rowcount > 0


class ModelPricingRepository:

    @classmethod
    async def get_active(
        cls, session: AsyncSession, provider: str, model: str
    ) -> Optional[ModelPricing]:
        result = await session.execute(
            select(ModelPricing).where(
                ModelPricing.provider == provider,
                ModelPricing.model == model,
                ModelPricing.is_active == True,
            )
        )
        return result.scalar_one_or_none()


class PromptVersionRepository:

    @classmethod
    async def create_from_prompt(
        cls,
        session: AsyncSession,
        prompt: Prompt,
        *,
        status: str = "draft",
        created_by: Optional[str] = None,
    ) -> PromptVersion:
        version_result = await session.execute(
            select(func.coalesce(func.max(PromptVersion.version), 0)).where(
                PromptVersion.prompt_id == prompt.id
            )
        )
        next_version = int(version_result.scalar_one()) + 1
        prompt_version = PromptVersion(
            prompt_id=prompt.id,
            version=next_version,
            status=status,
            content=prompt.content,
            variables=prompt.variables,
            created_by=created_by,
        )
        session.add(prompt_version)
        await session.flush()
        await session.refresh(prompt_version)
        return prompt_version


class ChatRepository:

    @classmethod
    async def create_session(
        cls, session: AsyncSession, title: str = "Новый чат", provider: str = "local_rag"
    ) -> ChatSession:
        chat_session = ChatSession(title=title, provider=provider)
        session.add(chat_session)
        await session.flush()
        await session.refresh(chat_session)
        return chat_session

    @classmethod
    async def get_session(
        cls, session: AsyncSession, session_id: uuid.UUID
    ) -> Optional[ChatSession]:
        result = await session.execute(
            select(ChatSession).where(ChatSession.id == session_id)
        )
        return result.scalar_one_or_none()

    @classmethod
    async def list_sessions(
        cls, session: AsyncSession, limit: int = 50
    ) -> List[ChatSession]:
        result = await session.execute(
            select(ChatSession)
            .order_by(ChatSession.updated_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    @classmethod
    async def get_messages(
        cls, session: AsyncSession, session_id: uuid.UUID
    ) -> List[ChatMessage]:
        result = await session.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at)
        )
        return list(result.scalars().all())

    @classmethod
    async def add_message(
        cls,
        session: AsyncSession,
        session_id: uuid.UUID,
        role: str,
        content: Any,
    ) -> ChatMessage:
        message = ChatMessage(session_id=session_id, role=role, content=content)
        session.add(message)
        await session.execute(
            update(ChatSession)
            .where(ChatSession.id == session_id)
            .values(updated_at=datetime.now(timezone.utc))
        )
        await session.flush()
        await session.refresh(message)
        return message

    @classmethod
    async def rename_session(
        cls, session: AsyncSession, session_id: uuid.UUID, title: str
    ) -> None:
        await session.execute(
            update(ChatSession)
            .where(ChatSession.id == session_id)
            .values(title=title)
        )

    @classmethod
    async def delete_session(
        cls, session: AsyncSession, session_id: uuid.UUID
    ) -> bool:
        result = await session.execute(
            delete(ChatSession).where(ChatSession.id == session_id)
        )
        return result.rowcount > 0


class AdminAuditLogRepository:

    @classmethod
    async def create(
        cls, session: AsyncSession, data: Dict[str, Any]
    ) -> AdminAuditLog:
        audit_log = AdminAuditLog(**data)
        session.add(audit_log)
        await session.flush()
        return audit_log
