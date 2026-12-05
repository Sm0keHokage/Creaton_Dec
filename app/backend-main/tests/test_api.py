"""Сквозные сценарии на тестовых персонах (КП-1...КП-4, Э-1, Э-2, Э-12). Нужна PostgreSQL."""

import pytest

pytestmark = pytest.mark.usefixtures("database")


async def test_health(client):
    assert (await client.get("/health")).json() == {"status": "ok"}
    ready = await client.get("/health/ready")
    assert ready.json()["checks"]["db"] == "ok"


async def test_requires_login(client):
    assert (await client.get("/api/me")).status_code == 401


async def test_personas_and_me(client, as_user):
    personas = (await client.get("/api/auth/personas")).json()
    assert {p["ad_login"] for p in personas} >= {"novikova.a", "petrova.m", "kuznetsov.d"}
    headers = await as_user("petrova.m")
    me = (await client.get("/api/me", headers=headers)).json()
    assert me["is_finance_function"] is True
    assert me["is_manager"] is True  # у Петровой есть подчинённый
    assert me["modules"] == {"recognition": False, "coffee": False}


async def test_cookie_session(client):
    response = await client.post("/api/auth/login", json={"ad_login": "kuznetsov.d"})
    assert "portal_session" in response.cookies
    assert (await client.get("/api/me")).json()["ad_login"] == "kuznetsov.d"
    await client.post("/api/auth/logout")
    client.cookies.clear()


async def test_home_newbie_vs_finance(client, as_user):
    """Главная разная для персон Э-1 и Э-2 (этап 5)."""
    newbie = (await client.get("/api/home", headers=await as_user("novikova.a"))).json()
    assert newbie["onboarding"]["show"] is True
    assert any(b["kind"] == "howto" for b in newbie["banners"])
    assert newbie["frequent"]["basis"] in ("department", "company")
    assert not any(i["service"]["is_finance"] for i in newbie["frequent"]["items"])

    finance = (await client.get("/api/home", headers=await as_user("petrova.m"))).json()
    assert finance["onboarding"]["show"] is False
    assert finance["frequent"]["basis"] == "history"
    assert finance["frequent"]["caption"] == "Подобрано по вашим заявкам"
    codes = [i["service"]["code"] for i in finance["frequent"]["items"]]
    assert codes[0] == "fin_robots_uuo"
    assert any(b["kind"] == "waiting" for b in finance["banners"])
    assert finance["categories"][0]["code"] == "finance"
    assert newbie["categories"][0]["code"] != "finance"
    assert len(finance["tickets"]) == 3
    assert {n["site"] for n in finance["news"]} <= {None, "Пермь"}


async def test_home_repeated_topic(client, as_user):
    home = (await client.get("/api/home", headers=await as_user("kuznetsov.d"))).json()
    topic = [b for b in home["banners"] if b["kind"] == "topic"]
    assert topic and "картридж" in topic[0]["title"].lower()


async def test_catalog_filters(client, as_user):
    headers = await as_user("belova.o")
    categories = (await client.get("/api/categories", headers=headers)).json()
    assert len(categories) == 10
    access = next(c for c in categories if c["code"] == "access")
    data = (await client.get(f"/api/categories/{access['id']}/services", headers=headers)).json()
    assert data["total"] == len(data["items"]) > 5
    assert sum(1 for s in data["items"] if s["is_top"]) == 3
    assert data["items"][0]["is_top"]
    filtered = (
        await client.get(f"/api/categories/{access['id']}/services", params={"sla": "1"}, headers=headers)
    ).json()
    assert 0 < filtered["total"] < data["total"]
    assert all(s["sla_days"] <= 1 for s in filtered["items"])

    finance = next(c for c in categories if c["code"] == "finance")
    all_fin = (await client.get(f"/api/categories/{finance['id']}/services", headers=headers)).json()
    my_bu = (
        await client.get(
            f"/api/categories/{finance['id']}/services", params={"my_bu": "true"}, headers=headers
        )
    ).json()
    assert my_bu["total"] < all_fin["total"]


async def test_search_scenarios(client, as_user):
    headers = await as_user("kuznetsov.d")
    water = (await client.get("/api/search/suggest", params={"q": "во"}, headers=headers)).json()
    assert any(i["service"]["code"] == "office_water" for i in water["items"])
    assert water["ask_assistant"] is True

    machine = (await client.get("/api/search", params={"q": "машина"}, headers=headers)).json()
    assert [c["label"] for c in machine["clarifications"]] == ["Автомобиль", "Виртуальная машина"]
    assert not machine["is_empty"]

    vpn = (await client.get("/api/search", params={"q": "впн"}, headers=headers)).json()
    assert vpn["results"][0]["service"]["code"] == "access_rdp"
    assert vpn["results"][0]["matched_term"] == "впн"

    typo = (await client.get("/api/search", params={"q": "прнтер"}, headers=headers)).json()
    assert any(r["service"]["code"] == "broken_printer" for r in typo["results"])

    popular = (
        await client.get("/api/search", params={"q": "доступ", "sort": "popular"}, headers=headers)
    ).json()
    pops = [r["service"]["popularity"] for r in popular["results"]]
    assert pops == sorted(pops, reverse=True)


async def test_empty_search_and_free_form(client, as_user):
    """КП-3: пустая выдача ведёт в свободную форму с предзаполненным текстом."""
    headers = await as_user("kuznetsov.d")
    empty = (await client.get("/api/search", params={"q": "квантовый телепорт"}, headers=headers)).json()
    assert empty["is_empty"] is True
    assert len(empty["popular"]) == 3
    assert empty["free_form"]["prefill_text"] == "квантовый телепорт"

    created = await client.post(
        "/api/tickets/free-form",
        json={
            "text": "квантовый телепорт",
            "description": "Не работает телепорт в переговорной",
            "urgency": "high",
            "search_id": empty["search_id"],
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    ticket = created.json()["ticket"]
    assert ticket["is_free_form"] and ticket["number"]

    report = (await client.get("/api/reports/empty-searches", headers=await as_user("sokolov.i"))).json()
    assert any(r["query"] == "квантовый телепорт" for r in report)


async def test_search_to_ticket_kp1(client, as_user):
    """КП-1: поиск «машина» -> уточнение -> услуга -> форма -> отправка."""
    headers = await as_user("lebedeva.k")
    found = (await client.get("/api/search", params={"q": "виртуальная машина"}, headers=headers)).json()
    vm = next(r for r in found["results"] if r["service"]["code"] == "tech_vm")
    assert (
        await client.post(
            f"/api/search/{found['search_id']}/click",
            json={"service_id": vm["service"]["id"]},
            headers=headers,
        )
    ).status_code == 200
    detail = (await client.get(f"/api/services/{vm['service']['id']}", headers=headers)).json()
    assert {f["name"] for f in detail["form"] if f["hidden"]} >= {"fio", "business_unit"}
    created = await client.post(
        "/api/tickets",
        json={
            "service_id": detail["id"],
            "fields": {"params": "Windows, 4 CPU, 8 ГБ"},
            "search_id": found["search_id"],
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["message"].startswith("Заявка № ")
    assert body["ticket"]["fields"]["fio"] == "Лебедева Ксения Андреевна"
    assert body["ticket"]["stage"]["index"] == 1

    pilot = (await client.get("/api/reports/pilot", headers=await as_user("sokolov.i"))).json()
    assert pilot["searches_with_ticket"] >= 1


async def test_form_validation_and_external(client, as_user):
    headers = await as_user("lebedeva.k")
    categories = (await client.get("/api/categories", headers=headers)).json()
    access = next(c for c in categories if c["code"] == "access")
    items = (await client.get(f"/api/categories/{access['id']}/services", headers=headers)).json()["items"]
    folder = next(s for s in items if s["code"] == "access_folder")
    bad = await client.post("/api/tickets", json={"service_id": folder["id"], "fields": {}}, headers=headers)
    assert bad.status_code == 422
    assert "path" in bad.json()["detail"]["errors"]
    idm = next(s for s in items if s["code"] == "access_idm")
    assert idm["external_url"]
    assert (
        await client.post("/api/tickets", json={"service_id": idm["id"]}, headers=headers)
    ).status_code == 400


async def test_repeat_and_own_tickets(client, as_user):
    """ФТ-22: «Повторить» открывает форму с полями прошлой заявки."""
    headers = await as_user("kuznetsov.d")
    page = (await client.get("/api/tickets", params={"limit": 50}, headers=headers)).json()
    extend = next(t for t in page["items"] if t["title"] == "Продлить учётную запись подрядчику")
    prefill = (await client.post(f"/api/tickets/{extend['id']}/repeat", headers=headers)).json()
    assert prefill["fields"]["contractor_fio"] == "Смирнов Олег Иванович"
    assert "fio" not in prefill["fields"]
    created = await client.post(
        "/api/tickets",
        json={
            "service_id": prefill["service"]["id"],
            "fields": {**prefill["fields"], "until": "2027-03-31"},
            "repeat_of_id": prefill["repeat_of_id"],
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text

    other = await as_user("petrova.m")
    assert (await client.get(f"/api/tickets/{extend['id']}", headers=other)).status_code == 404

    waiting = (await client.get("/api/tickets", params={"status": "waiting"}, headers=other)).json()
    assert waiting["total"] >= 1
    ticket_id = waiting["items"][0]["id"]
    replied = await client.post(
        f"/api/tickets/{ticket_id}/reply", json={"text": "Роль: пользователь, для сверки"}, headers=other
    )
    assert replied.status_code == 200, replied.text
    assert replied.json()["status"] == "in_progress"


async def test_favorites(client, as_user):
    headers = await as_user("gromova.t")
    services = (
        await client.get("/api/admin/services", headers=await as_user("sokolov.i"), params={"limit": 20})
    ).json()["items"]
    ids = [s["id"] for s in services if not s["external_url"]][:9]
    for service_id in ids[:8]:
        assert (await client.put(f"/api/favorites/{service_id}", headers=headers)).status_code == 200
    assert (await client.put(f"/api/favorites/{ids[8]}", headers=headers)).status_code == 409
    order = list(reversed(ids[:8]))
    reordered = (
        await client.put("/api/favorites/order", json={"service_ids": order}, headers=headers)
    ).json()
    assert [s["id"] for s in reordered] == order
    remaining = (await client.delete(f"/api/favorites/{ids[0]}", headers=headers)).json()
    assert len(remaining) == 7


async def test_bot_ndfl_in_three_actions(client, as_user):
    """КП-4: Помощник -> «справка 2ндфл» -> «Отправить» -> заявка создана."""
    headers = await as_user("zaitseva.o")
    start = (await client.get("/api/bot/start", headers=headers)).json()
    assert [b["label"] for b in start["buttons"]] == [
        "Мои заявки",
        "Создать заявку",
        "Справки",
        "Контакты",
        "Позвать оператора",
    ]
    reply = (await client.post("/api/bot/message", json={"text": "справка 2ндфл"}, headers=headers)).json()
    draft = reply["draft"]
    assert draft["service"]["code"] == "hr_ndfl"
    assert draft["values"]["copies"] == 1
    assert any(b["action"] == "confirm" for b in reply["buttons"])
    done = await client.post(
        "/api/bot/confirm-ticket",
        json={"service_id": draft["service"]["id"], "fields": draft["values"]},
        headers=headers,
    )
    assert done.status_code == 200, done.text
    assert "создана" in done.json()["messages"][0]["text"]


async def test_bot_tree_kb_and_feedback(client, as_user):
    headers = await as_user("zaitseva.o")
    start = (await client.get("/api/bot/start", headers=headers)).json()
    my_tickets = next(b for b in start["buttons"] if b["label"] == "Мои заявки")
    reply = (
        await client.post("/api/bot/message", json={"node_id": my_tickets["node_id"]}, headers=headers)
    ).json()
    statuses = next(b for b in reply["buttons"] if b["label"] == "Что значат статусы")
    article = (
        await client.post("/api/bot/message", json={"node_id": statuses["node_id"]}, headers=headers)
    ).json()
    assert article["feedback"] is True and "Запрос данных" in article["messages"][0]["text"]

    nothing = (
        await client.post("/api/bot/message", json={"text": "абракадабра фываолдж"}, headers=headers)
    ).json()
    assert any(b["action"] == "operator" for b in nothing["buttons"])
    not_helped = (
        await client.post(
            "/api/bot/feedback",
            json={"helped": False, "history": [{"role": "user", "text": "абракадабра фываолдж"}]},
            headers=headers,
        )
    ).json()
    assert not_helped["free_form_text"] == "абракадабра фываолдж"


async def test_admin_roles_and_synonym(client, as_user):
    employee = await as_user("kuznetsov.d")
    assert (await client.get("/api/admin/services", headers=employee)).status_code == 403
    assert (await client.get("/api/reports/pilot", headers=employee)).status_code == 403

    first_line = await as_user("ivanov.p")
    services = (await client.get("/api/search", params={"q": "картридж"}, headers=first_line)).json()[
        "results"
    ]
    cartridge = next(r for r in services if r["service"]["code"] == "tech_cartridge")["service"]
    created = await client.post(
        "/api/admin/synonyms",
        json={"term": "Тонер-картридж кончился", "service_id": cartridge["id"]},
        headers=first_line,
    )
    assert created.status_code == 201, created.text
    found = (
        await client.get("/api/search", params={"q": "тонер картридж кончился"}, headers=first_line)
    ).json()
    assert found["results"][0]["service"]["code"] == "tech_cartridge"
    assert (
        await client.delete(f"/api/admin/synonyms/{created.json()['id']}", headers=first_line)
    ).status_code == 200


async def test_notifications_and_push(client, as_user):
    headers = await as_user("lebedeva.k")
    page = (await client.get("/api/notifications", headers=headers)).json()
    assert page["total"] >= 1  # «Заявка создана» из test_search_to_ticket_kp1
    first = page["items"][0]
    assert (await client.post(f"/api/notifications/{first['id']}/read", headers=headers)).status_code == 200
    sub = await client.post(
        "/api/push/subscriptions",
        json={"endpoint": "https://push.example.local/abc", "keys": {"p256dh": "key", "auth": "auth"}},
        headers=headers,
    )
    assert sub.status_code == 201
    prefs = await client.patch(
        "/api/me/notification-settings", json={"prefs": {"ticket_status": False}}, headers=headers
    )
    assert prefs.json()["settings"]["notification_prefs"]["ticket_status"] is False
    assert (
        await client.delete(f"/api/push/subscriptions/{sub.json()['id']}", headers=headers)
    ).status_code == 200


async def test_status_sync_creates_notification(client, as_user):
    from portal.db import session_factory
    from portal.integrations.itilium import StubItiliumClient
    from portal.models import Ticket
    from portal.services.tickets import apply_changes

    headers = await as_user("belov.k")
    service = (await client.get("/api/search", params={"q": "картридж"}, headers=headers)).json()["results"][
        0
    ]
    created = (
        await client.post(
            "/api/tickets",
            json={"service_id": service["service"]["id"], "fields": {"printer": "Склад"}},
            headers=headers,
        )
    ).json()
    stub = StubItiliumClient()
    async with session_factory()() as session:
        ticket = await session.get(Ticket, created["ticket"]["id"])
        await stub.set_status(ticket.itilium_id, "data_request")
        change = await stub.get_ticket(ticket.itilium_id)
        assert await apply_changes(session, [change]) == 1
    page = (await client.get("/api/notifications", headers=headers)).json()
    assert page["items"][0]["type"] == "data_request"
    home = (await client.get("/api/home", headers=headers)).json()
    assert any(b["kind"] == "waiting" for b in home["banners"])


async def test_attachment_upload(client, as_user):
    headers = await as_user("fedorov.v")
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
    uploaded = await client.post(
        "/api/attachments", files={"file": ("photo.png", png, "image/png")}, headers=headers
    )
    assert uploaded.status_code == 201, uploaded.text
    exe = await client.post(
        "/api/attachments", files={"file": ("a.exe", b"MZ\x90\x00\x03", "image/png")}, headers=headers
    )
    assert exe.status_code == 415
    created = await client.post(
        "/api/tickets/free-form",
        json={"text": "Сломался станок", "attachment_ids": [uploaded.json()["id"]]},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    assert len(created.json()["ticket"]["attachments"]) == 1


async def test_autoreply_and_rag_export(client):
    assert (await client.get("/api/autoreply/link", params={"text": "x"})).status_code == 401
    key = {"X-Internal-Key": "test-internal"}
    reply = (
        await client.get(
            "/api/autoreply/link", params={"text": "Добрый день, не печатает принтер"}, headers=key
        )
    ).json()
    assert reply["service_name"] == "Проблема с принтером"
    assert "/services/" in reply["url"]
    export = (await client.get("/api/internal/rag/export", headers=key)).json()
    assert len(export["cards"]) > 80 and export["kb"]
    ndfl = next(c for c in export["cards"] if c["code"] == "hr_ndfl")
    assert "fio" in ndfl["auto_fields"] and ndfl["required_fields"]


async def test_openapi(client):
    schema = (await client.get("/api/openapi.json")).json()
    assert "/api/search" in schema["paths"] and "/api/bot/confirm-ticket" in schema["paths"]
