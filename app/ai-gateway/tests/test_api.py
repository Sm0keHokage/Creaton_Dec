import pytest
from app.settings import settings


@pytest.mark.asyncio
async def test_complete_endpoint(client, llm_router):
    from main import app
    from app.dependencies import get_llm_router, verify_api_key
    from app.db.database import get_db_write

    async def no_db_session():
        yield None

    app.dependency_overrides[get_llm_router] = lambda: llm_router
    app.dependency_overrides[verify_api_key] = lambda: "test-key"
    app.dependency_overrides[get_db_write] = no_db_session

    response = await client.post(
        "/api/complete",
        headers={"X-API-Key": "test-key"},
        json={
            "messages": [{"role": "user", "content": "Hello"}],
            "provider": "auto",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert "content" in data
    assert "provider" in data
    assert "latency_ms" in data


@pytest.mark.asyncio
async def test_health_endpoint(client, llm_router):
    from main import app
    from app.dependencies import get_llm_router
    app.dependency_overrides[get_llm_router] = lambda: llm_router

    response = await client.get(
        "/api/health",
        headers={"X-API-Key": "test-key"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] in ("ok", "degraded")
    assert "providers" in data


@pytest.mark.asyncio
async def test_invalid_api_key(client, llm_router, monkeypatch):
    from main import app
    from app.dependencies import get_llm_router
    from app.db.database import get_db_write

    async def no_db_session():
        yield None

    app.dependency_overrides[get_llm_router] = lambda: llm_router
    app.dependency_overrides[get_db_write] = no_db_session
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "ALLOWED_API_KEYS_STR", "test-key")

    response = await client.post(
        "/api/complete",
        headers={"X-API-Key": "wrong-key"},
        json={"messages": [{"role": "user", "content": "Hi"}]},
    )
    assert response.status_code == 403
