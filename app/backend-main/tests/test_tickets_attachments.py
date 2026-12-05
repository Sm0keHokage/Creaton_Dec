"""Вложения: проверка текста целиком, имя по типу файла, квота и очистка неприкреплённых. Нужна PostgreSQL."""

import asyncio
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select, update

from portal.clock import utcnow
from portal.config import get_settings
from portal.db import session_factory
from portal.models import Attachment, Employee

pytestmark = pytest.mark.usefixtures("database")

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100


async def _upload(client, headers, name: str, data: bytes, content_type: str = "text/plain"):
    return await client.post("/api/attachments", files={"file": (name, data, content_type)}, headers=headers)


async def _employee_id(login: str) -> int:
    async with session_factory()() as session:
        return await session.scalar(select(Employee.id).where(Employee.ad_login == login))


def _exists(path: str) -> bool:
    return Path(path).exists()


def _listdir(directory: Path) -> set[str]:
    return {p.name for p in directory.iterdir()} if directory.is_dir() else set()


async def _files(login: str) -> set[str]:
    return _listdir(Path(get_settings().upload_dir) / str(await _employee_id(login)))


async def _expire(*ids: str) -> None:
    expired = utcnow() - timedelta(hours=get_settings().upload_orphan_hours + 1)
    async with session_factory()() as session:
        await session.execute(
            update(Attachment)
            .where(Attachment.id.in_([uuid.UUID(i) for i in ids]))
            .values(created_at=expired)
        )
        await session.commit()


async def test_text_is_checked_whole(client, as_user):
    headers = await as_user("fedorov.v")
    before = await _files("fedorov.v")
    # Первые 64 байта - текст, дальше управляющие байты, битый UTF-8 или оборванный символ
    broken = [
        b"x" * 100 + b"\x00\x01\x02",
        b"x" * 100 + b"\xff" + b"y" * 10,
        "Привет ".encode() * 20 + b"\xd0",
    ]
    for data in broken:
        assert (await _upload(client, headers, "log.txt", data)).status_code == 415
    assert await _files("fedorov.v") == before
    ok = await _upload(client, headers, "notes.txt", "Строка 1\r\nСтрока 2\tс табуляцией\n".encode() * 50)
    assert ok.status_code == 201, ok.text


async def test_extension_follows_detected_type(client, as_user):
    headers = await as_user("fedorov.v")
    script = await _upload(client, headers, "evil.bat", b"@echo off\r\ndel /q C:\\temp\r\n")
    assert script.status_code == 201, script.text
    assert script.json()["filename"] == "evil.txt"
    page = await _upload(client, headers, "page.html", b"<html><script>alert(1)</script></html>")
    assert page.json()["filename"] == "page.txt"
    assert (await _upload(client, headers, "app.LOG", b"started\n")).json()["filename"] == "app.LOG"
    assert (await _upload(client, headers, "photo.jpeg", PNG, "image/png")).json()["filename"] == "photo.png"
    download = await client.get(f"/api/attachments/{page.json()['id']}", headers=headers)
    assert download.status_code == 200
    assert download.headers["content-type"].startswith("text/plain")
    assert download.headers["x-content-type-options"] == "nosniff"


async def test_pending_quota(client, as_user, monkeypatch):
    headers = await as_user("kovalev.n")
    employee_id = await _employee_id("kovalev.n")
    async with session_factory()() as session:
        pending = await session.scalar(
            select(func.count())
            .select_from(Attachment)
            .where(Attachment.employee_id == employee_id, Attachment.ticket_id.is_(None))
        )
    settings = get_settings()
    monkeypatch.setattr(settings, "upload_pending_max_files", pending + 2)
    ids = []
    for _ in range(2):
        uploaded = await _upload(client, headers, "photo.png", PNG, "image/png")
        assert uploaded.status_code == 201, uploaded.text
        ids.append(uploaded.json()["id"])
    assert (await _upload(client, headers, "photo.png", PNG, "image/png")).status_code == 429

    # По объёму: файл, который не помещается в квоту, не остаётся на диске
    monkeypatch.setattr(settings, "upload_pending_max_files", pending + 10)
    monkeypatch.setattr(settings, "upload_pending_max_mb", 0)
    before = await _files("kovalev.n")
    assert (await _upload(client, headers, "photo.png", PNG, "image/png")).status_code == 429
    assert await _files("kovalev.n") == before

    # Вложения, ушедшие с заявкой, квоту больше не занимают
    monkeypatch.setattr(settings, "upload_pending_max_files", pending + 2)
    monkeypatch.setattr(settings, "upload_pending_max_mb", 100)
    created = await client.post(
        "/api/tickets/free-form",
        json={"text": "Не включается проектор", "attachment_ids": ids},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    assert (await _upload(client, headers, "photo.png", PNG, "image/png")).status_code == 201


async def test_cleanup_removes_only_old_orphans(client, as_user):
    from portal.jobs.scheduler import cleanup_attachments

    headers = await as_user("gromova.t")
    ids = {}
    for name in ("old", "fresh", "attached"):
        uploaded = await _upload(client, headers, f"{name}.png", PNG, "image/png")
        assert uploaded.status_code == 201, uploaded.text
        ids[name] = uploaded.json()["id"]
    created = await client.post(
        "/api/tickets/free-form",
        json={"text": "Не работает датчик на линии", "attachment_ids": [ids["attached"]]},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    await _expire(ids["old"], ids["attached"])
    async with session_factory()() as session:
        paths = {name: (await session.get(Attachment, uuid.UUID(i))).storage_path for name, i in ids.items()}

    assert await cleanup_attachments() >= 1

    async with session_factory()() as session:
        left = set(
            await session.scalars(
                select(Attachment.id).where(Attachment.id.in_([uuid.UUID(i) for i in ids.values()]))
            )
        )
    assert left == {uuid.UUID(ids["fresh"]), uuid.UUID(ids["attached"])}
    assert not _exists(paths["old"])
    assert _exists(paths["fresh"]) and _exists(paths["attached"])
    ticket_id = created.json()["ticket"]["id"]
    assert len((await client.get(f"/api/tickets/{ticket_id}", headers=headers)).json()["attachments"]) == 1


def test_reset_clears_only_uploads(tmp_path):
    from portal.seed.importers import _clear_uploads

    upload = tmp_path / "5" / uuid.uuid4().hex
    keep = [tmp_path / "5" / "notes.txt", tmp_path / "other" / uuid.uuid4().hex, tmp_path / "top.txt"]
    for path in [upload, *keep]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    _clear_uploads(tmp_path)
    assert not upload.exists() and all(p.exists() for p in keep)
    _clear_uploads(tmp_path / "missing")


async def test_cleanup_waits_for_claim(client, as_user):
    """Очистка не удаляет вложение, которое в этот момент прикрепляется к заявке."""
    from portal.services.profile import load_user
    from portal.services.tickets import _claim_attachments, cleanup_orphan_attachments

    headers = await as_user("gromova.t")
    created = await client.post("/api/tickets/free-form", json={"text": "Шумит вентилятор"}, headers=headers)
    ticket_id = created.json()["ticket"]["id"]
    uploaded = await _upload(client, headers, "late.png", PNG, "image/png")
    attachment_id = uploaded.json()["id"]
    await _expire(attachment_id)

    async with session_factory()() as claim, session_factory()() as cleaner:
        user = await load_user(claim, await _employee_id("gromova.t"))
        [attachment] = await _claim_attachments(claim, user, [uuid.UUID(attachment_id)])
        cleanup = asyncio.create_task(cleanup_orphan_attachments(cleaner))
        await asyncio.sleep(0.3)
        assert not cleanup.done()
        attachment.ticket_id = ticket_id
        await claim.commit()
        await cleanup

    async with session_factory()() as session:
        assert (await session.get(Attachment, uuid.UUID(attachment_id))).ticket_id == ticket_id


async def test_delete_pending_attachment(client, as_user):
    headers = await as_user("novikova.a")
    uploaded = await _upload(client, headers, "photo.png", PNG, "image/png")
    assert uploaded.status_code == 201, uploaded.text
    attachment_id = uploaded.json()["id"]
    assert uuid.UUID(attachment_id).hex in await _files("novikova.a")

    # чужое вложение не удалить
    other = await as_user("sidorov.a")
    assert (await client.delete(f"/api/attachments/{attachment_id}", headers=other)).status_code == 404
    deleted = await client.delete(f"/api/attachments/{attachment_id}", headers=headers)
    assert deleted.status_code == 204, deleted.text
    assert uuid.UUID(attachment_id).hex not in await _files("novikova.a")
    assert (await client.delete(f"/api/attachments/{attachment_id}", headers=headers)).status_code == 404


async def test_abandoned_attachments_give_way(client, as_user, monkeypatch):
    """Файлы, брошенные больше часа назад (чат Помощника, заменённый файл), не блокируют новые загрузки."""
    headers = await as_user("sidorov.a")
    employee_id = await _employee_id("sidorov.a")
    async with session_factory()() as session:
        pending = await session.scalar(
            select(func.count())
            .select_from(Attachment)
            .where(Attachment.employee_id == employee_id, Attachment.ticket_id.is_(None))
        )
    monkeypatch.setattr(get_settings(), "upload_pending_max_files", pending + 2)
    old = [(await _upload(client, headers, "a.png", PNG, "image/png")).json()["id"] for _ in range(2)]
    assert (await _upload(client, headers, "b.png", PNG, "image/png")).status_code == 429

    async with session_factory()() as session:
        await session.execute(
            update(Attachment)
            .where(Attachment.id == uuid.UUID(old[0]))
            .values(created_at=utcnow() - timedelta(hours=2))
        )
        await session.commit()
    fresh = await _upload(client, headers, "c.png", PNG, "image/png")
    assert fresh.status_code == 201, fresh.text
    async with session_factory()() as session:
        assert await session.get(Attachment, uuid.UUID(old[0])) is None
        assert await session.get(Attachment, uuid.UUID(old[1])) is not None
    assert uuid.UUID(old[0]).hex not in await _files("sidorov.a")
