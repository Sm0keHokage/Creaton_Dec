from unittest.mock import AsyncMock

import pytest

from app.admin.dependencies import (
    create_admin_session_token,
    verify_admin_session_token,
)
from app.dependencies import rate_limiter
from app.settings import settings


def test_admin_session_token_is_signed():
    token = create_admin_session_token(settings.ADMIN.USERNAME)

    assert verify_admin_session_token(token) is True
    assert verify_admin_session_token(f"{token}tampered") is False


def test_production_runtime_settings_reject_wildcard_cors(monkeypatch):
    from main import validate_runtime_settings

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "ALLOWED_ORIGINS_STR", "*")
    monkeypatch.setattr(settings.ADMIN, "COOKIE_SECURE", True)

    with pytest.raises(RuntimeError, match="ALLOWED_ORIGINS"):
        validate_runtime_settings()


@pytest.mark.asyncio
async def test_api_rate_limit_returns_429(client, llm_router, monkeypatch):
    from main import app
    from app.dependencies import get_llm_router
    from app.db.database import get_db_write
    import app.routers.llm as llm_module

    async def no_db_session():
        yield None

    rate_limiter.reset()
    monkeypatch.setattr(rate_limiter, "limit", 1)
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "ALLOWED_API_KEYS_STR", "test-key")
    monkeypatch.setattr(llm_module, "create_request_log", AsyncMock())

    app.dependency_overrides[get_llm_router] = lambda: llm_router
    app.dependency_overrides[get_db_write] = no_db_session

    payload = {
        "messages": [{"role": "user", "content": "Hello"}],
        "provider": "auto",
    }

    first = await client.post(
        "/api/complete",
        headers={"X-API-Key": "test-key", "X-Source": "rate-test"},
        json=payload,
    )
    second = await client.post(
        "/api/complete",
        headers={"X-API-Key": "test-key", "X-Source": "rate-test"},
        json=payload,
    )

    assert first.status_code == 200
    assert second.status_code == 429
    assert "Retry-After" in second.headers


@pytest.mark.asyncio
async def test_metrics_endpoint_exposes_prometheus_text(client):
    response = await client.get("/metrics")

    assert response.status_code == 200
    assert "ai_gateway_requests_total" in response.text
