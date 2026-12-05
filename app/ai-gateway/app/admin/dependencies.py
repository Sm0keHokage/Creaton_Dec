import base64
import hashlib
import hmac
import secrets
import time
from fastapi import HTTPException, Request
from app.settings import settings


def _sign_admin_payload(payload: str) -> str:
    secret = settings.ADMIN.SECRET_TOKEN.encode()
    signature = hmac.new(secret, payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(signature).decode().rstrip("=")


def create_admin_session_token(username: str) -> str:
    expires_at = int(time.time()) + settings.ADMIN.SESSION_TTL
    payload = f"{username}:{expires_at}"
    signature = _sign_admin_payload(payload)
    return f"{payload}:{signature}"


def verify_admin_session_token(token: str | None) -> bool:
    if not token:
        return False

    try:
        username, expires_at_raw, signature = token.rsplit(":", 2)
        expires_at = int(expires_at_raw)
    except (ValueError, TypeError):
        return False

    if username != settings.ADMIN.USERNAME or expires_at < int(time.time()):
        return False

    expected = _sign_admin_payload(f"{username}:{expires_at}")
    return secrets.compare_digest(signature, expected)


async def require_admin(request: Request):
    token = request.cookies.get("admin_token")
    if not verify_admin_session_token(token):
        raise HTTPException(
            status_code=302,
            headers={"Location": "/admin/login"}
        )
    return token
