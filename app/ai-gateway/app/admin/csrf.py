import base64
import hashlib
import hmac
import secrets

from fastapi import HTTPException

from app.settings import settings


def create_csrf_token(session_token: str) -> str:
    nonce = secrets.token_urlsafe(16)
    payload = f"{session_token}:{nonce}"
    signature = hmac.new(
        settings.ADMIN.SECRET_TOKEN.encode(),
        payload.encode(),
        hashlib.sha256,
    ).digest()
    encoded_signature = base64.urlsafe_b64encode(signature).decode().rstrip("=")
    return f"{nonce}:{encoded_signature}"


def verify_csrf_token(session_token: str, csrf_token: str | None) -> bool:
    if not session_token or not csrf_token:
        return False
    try:
        nonce, signature = csrf_token.rsplit(":", 1)
    except ValueError:
        return False
    expected = create_csrf_token_for_nonce(session_token, nonce)
    return hmac.compare_digest(csrf_token, expected)


def create_csrf_token_for_nonce(session_token: str, nonce: str) -> str:
    payload = f"{session_token}:{nonce}"
    signature = hmac.new(
        settings.ADMIN.SECRET_TOKEN.encode(),
        payload.encode(),
        hashlib.sha256,
    ).digest()
    encoded_signature = base64.urlsafe_b64encode(signature).decode().rstrip("=")
    return f"{nonce}:{encoded_signature}"


def require_valid_csrf(session_token: str, csrf_token: str | None) -> None:
    if not verify_csrf_token(session_token, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
