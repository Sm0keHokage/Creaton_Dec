import logging
from typing import Any, Dict, Optional

from app.db.database import session_local
from app.db.repositories import AdminAuditLogRepository

logger = logging.getLogger(__name__)


async def create_admin_audit_log(
    *,
    actor: Optional[str],
    action: str,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    ip_address: Optional[str] = None,
    metadata_json: Optional[Dict[str, Any]] = None,
) -> None:
    try:
        async with session_local.begin() as session:
            await AdminAuditLogRepository.create(
                session,
                {
                    "actor": actor,
                    "action": action,
                    "entity_type": entity_type,
                    "entity_id": entity_id,
                    "ip_address": ip_address,
                    "metadata_json": metadata_json,
                },
            )
    except Exception:
        logger.exception("[ADMIN AUDIT] Failed to persist audit log")
