import hashlib
import secrets
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ApiKey
from app.db.repositories import ApiKeyRepository


@dataclass
class CreatedApiKey:
    api_key: ApiKey
    secret: str


def hash_api_key(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def generate_api_key_secret() -> str:
    return f"agw_{secrets.token_urlsafe(32)}"


def api_key_prefix(secret: str) -> str:
    return secret[:12]


async def create_api_key(
    session: AsyncSession,
    *,
    name: str,
    owner: Optional[str] = None,
    source: Optional[str] = None,
) -> CreatedApiKey:
    secret = generate_api_key_secret()
    api_key = await ApiKeyRepository.create(
        session,
        name=name,
        owner=owner,
        source=source,
        key_hash=hash_api_key(secret),
        key_prefix=api_key_prefix(secret),
    )
    return CreatedApiKey(api_key=api_key, secret=secret)


async def verify_db_api_key(
    session: AsyncSession,
    secret: str,
) -> Optional[ApiKey]:
    api_key = await ApiKeyRepository.get_active_by_hash(
        session,
        hash_api_key(secret),
    )
    if api_key:
        await ApiKeyRepository.mark_used(session, api_key.id)
    return api_key
