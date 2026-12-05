"""Тесты API работают на отдельной БД <имя>_test: она создаётся, мигрируется и наполняется демо-данными.
Без доступной PostgreSQL API-тесты пропускаются (при REQUIRE_DB=1 - падают), модульные - выполняются."""

import asyncio
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_db_ready: bool | None = None
_db_error = ""


def _test_database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL") or os.environ.get(
        "DATABASE_URL", "postgresql+asyncpg://portal:portal@localhost:5432/portal"
    )
    base, _, name = url.rpartition("/")
    return url if name.endswith("_test") else f"{base}/{name}_test"


async def _ensure_database(url: str) -> None:
    import asyncpg

    plain = url.replace("postgresql+asyncpg://", "postgresql://")
    base, _, name = plain.rpartition("/")
    conn = await asyncpg.connect(f"{base}/postgres", timeout=5)
    try:
        exists = await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", name)
        if not exists:
            await conn.execute(f'CREATE DATABASE "{name}"')
    finally:
        await conn.close()


def pytest_configure(config):
    url = _test_database_url()
    os.environ["DATABASE_URL"] = url
    # Отдельная база Redis: кэш популярности тестовой БД не должен попасть в рабочий
    redis_base = os.environ.get("REDIS_URL", "redis://localhost:6379/0").rsplit("/", 1)[0]
    os.environ["REDIS_URL"] = f"{redis_base}/15"
    os.environ["DB_NULL_POOL"] = "true"
    os.environ["SCHEDULER_ENABLED"] = "false"
    os.environ["AUTH_MODE"] = "demo"
    os.environ["RAG_MODE"] = "stub"
    os.environ["ITILIUM_MODE"] = "stub"
    os.environ["INTERNAL_API_KEY"] = "test-internal"
    os.environ["SECRET_KEY"] = "test-secret"
    os.environ["UPLOAD_DIR"] = str(Path(tempfile.gettempdir()) / "portal-test-uploads")
    os.environ["VAPID_PRIVATE_KEY"] = ""


def db_available() -> bool:
    global _db_ready, _db_error
    if _db_ready is None:
        try:
            asyncio.run(_ensure_database(os.environ["DATABASE_URL"]))
            env = {**os.environ, "PYTHONPATH": str(ROOT)}
            for args in (["migrate"], ["seed", "--reset"]):
                subprocess.run(
                    [sys.executable, "-m", "portal.cli", *args],
                    cwd=ROOT,
                    env=env,
                    check=True,
                    capture_output=True,
                    text=True,
                )
            _db_ready = True
        except subprocess.CalledProcessError as exc:
            _db_ready, _db_error = False, exc.stderr[-2000:]
        except Exception as exc:  # noqa: BLE001
            _db_ready, _db_error = False, repr(exc)
    return _db_ready


@pytest.fixture(scope="session")
def database():
    if not db_available():
        message = f"PostgreSQL для тестов недоступна: {_db_error}"
        # В CI (REQUIRE_DB=1) API-тесты не должны молча пропускаться
        if os.environ.get("REQUIRE_DB"):
            pytest.fail(message)
        pytest.skip(message)
    return True


@pytest.fixture
async def client(database):
    import httpx

    from portal.db import dispose_engine
    from portal.main import app
    from portal.redis_client import close_redis

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
    # Движок БД и Redis привязаны к циклу событий теста: закрываем их вместе с ним
    await dispose_engine()
    await close_redis()


async def login(http, ad_login: str) -> dict[str, str]:
    response = await http.post("/api/auth/login", json={"ad_login": ad_login})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture
def as_user(client):
    async def factory(ad_login: str) -> dict[str, str]:
        return await login(client, ad_login)

    return factory
