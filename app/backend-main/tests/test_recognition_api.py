"""Сквозные сценарии признания и кофе-встреч на демо-персонах. Нужна PostgreSQL."""

import asyncio
from datetime import UTC, datetime

import pytest

from portal.config import get_settings
from portal.services.recognition import current_quarter

pytestmark = pytest.mark.usefixtures("database")

LONG_TEXT = (
    "Коллега за один день перенастроил выгрузку отчётов для нашего отдела и показал, как ей пользоваться. "
    "Теперь еженедельный отчёт готовится за десять минут вместо двух часов."
)


async def test_thanks_rules(client, as_user):
    newbie = await as_user("novikova.a")
    lebedeva = (await client.get("/api/employees", params={"q": "Лебедева"}, headers=newbie)).json()[0]
    same = (
        await client.post(
            "/api/thanks/check", json={"recipient_id": lebedeva["id"], "text": LONG_TEXT}, headers=newbie
        )
    ).json()
    assert same["blocked_message"] == "Благодарности внутри департамента не учитываются в программе"
    assert (
        await client.post(
            "/api/thanks",
            json={"recipient_id": lebedeva["id"], "reason": "values", "text": LONG_TEXT},
            headers=newbie,
        )
    ).status_code == 400

    manager = await as_user("sidorov.a")
    kuz = (await client.get("/api/employees", params={"q": "Кузнецов"}, headers=manager)).json()[0]
    check = (
        await client.post(
            "/api/thanks/check", json={"recipient_id": kuz["id"], "text": "Коротко"}, headers=manager
        )
    ).json()
    assert [r["code"] for r in check["allowed_reasons"]] == ["team_improvement"]
    assert check["blocked_message"] is None
    assert check["remaining_chars"] == 100 - len("Коротко")
    assert "text" in check["errors"]


async def test_thanks_to_merch_path(client, as_user):
    """Из закрытой заявки -> согласование HR -> итоги квартала -> профиль -> мерч -> администратор мерча."""
    sender = await as_user("kuznetsov.d")
    tickets = (
        await client.get("/api/tickets", params={"status": "closed", "limit": 50}, headers=sender)
    ).json()
    ticket = None
    for item in tickets["items"]:
        detail = (await client.get(f"/api/tickets/{item['id']}", headers=sender)).json()
        if detail["can_thank_executor"]:
            ticket = detail
            break
    assert ticket is not None
    created = await client.post(
        "/api/thanks",
        json={"ticket_id": ticket["id"], "reason": "beyond_duty", "text": LONG_TEXT},
        headers=sender,
    )
    assert created.status_code == 201, created.text
    thanks = created.json()
    assert thanks["status"] == "pending" and thanks["source"] == "ticket"
    assert thanks["recipient"]["id"] == ticket["executor_id"]

    hr = await as_user("orlova.e")
    queue = (await client.get("/api/hr/thanks", headers=hr)).json()
    assert any(t["id"] == thanks["id"] for t in queue["items"])
    approved = await client.post(f"/api/hr/thanks/{thanks['id']}/approve", json={}, headers=hr)
    assert approved.status_code == 200, approved.text

    executor = await as_user("ivanov.p")
    before = (await client.get("/api/me/grains", headers=executor)).json()["balance"]
    closed = (await client.post(f"/api/hr/quarters/{current_quarter()}/close", headers=hr)).json()
    assert closed["released"] >= 2
    after = (await client.get("/api/me/grains", headers=executor)).json()["balance"]
    assert after == before + 20  # благодарность из заявки и демо-благодарность текущего квартала
    again = (await client.post(f"/api/hr/quarters/{current_quarter()}/close", headers=hr)).json()
    assert again["credited"] == 0
    assert (await client.get("/api/me/grains", headers=executor)).json()["balance"] == after

    notes = (await client.get("/api/notifications", headers=executor)).json()["items"]
    assert any(n["type"] == "quarter_results" for n in notes)
    received = (
        await client.get("/api/thanks/mine", params={"direction": "received"}, headers=executor)
    ).json()
    assert any(t["id"] == thanks["id"] for t in received["items"])
    feed = (await client.get("/api/feed", headers=sender)).json()
    assert any(t["id"] == thanks["id"] for t in feed["items"])

    shop = (await client.get("/api/merch", headers=executor)).json()
    badge = next(i for i in shop["items"] if i["code"] == "badge")
    order = await client.post(
        "/api/merch/orders", json={"item_id": badge["id"], "site": "Пермь"}, headers=executor
    )
    assert order.status_code == 201, order.text
    assert order.json()["balance"] == after - badge["price"]

    admin = await as_user("zaitseva.o")
    admin_notes = (await client.get("/api/notifications", headers=admin)).json()["items"]
    assert any(n["type"] == "merch_admin" and "Иванов" in (n["body"] or "") for n in admin_notes)
    orders = (await client.get("/api/merch-admin/orders", params={"status": "placed"}, headers=admin)).json()
    order_id = order.json()["order"]["id"]
    assert any(o["id"] == order_id for o in orders["items"])
    ready = await client.patch(f"/api/merch-admin/orders/{order_id}", json={"status": "ready"}, headers=admin)
    assert ready.json()["status"] == "ready"
    assert (
        await client.patch(f"/api/merch-admin/orders/{order_id}", json={"status": "placed"}, headers=admin)
    ).status_code == 422
    notes = (await client.get("/api/notifications", headers=executor)).json()["items"]
    assert any(n["type"] == "merch_status" for n in notes)
    assert (await client.get("/api/merch-admin/orders", headers=executor)).status_code == 403


async def test_hr_flags_return_and_edit(client, as_user):
    hr = await as_user("orlova.e")
    queue = (await client.get("/api/hr/thanks", params={"flagged_only": True}, headers=hr)).json()
    codes = {f["code"] for t in queue["items"] for f in t["flags"]}
    assert {"mutual", "duplicate_text"} <= codes
    mutual = next(
        t
        for t in queue["items"]
        if any(f["code"] == "mutual" for f in t["flags"]) and t["sender"]["fio"].startswith("Кузнецов")
    )
    returned = await client.post(
        f"/api/hr/thanks/{mutual['id']}/return",
        json={"comment": "Уточните, какой результат получился"},
        headers=hr,
    )
    assert returned.json()["status"] == "returned"
    assert (
        await client.post(f"/api/hr/thanks/{mutual['id']}/approve", json={}, headers=hr)
    ).status_code == 409

    sender = await as_user("kuznetsov.d")
    mine = (await client.get("/api/thanks/mine", headers=sender)).json()["items"]
    row = next(t for t in mine if t["id"] == mutual["id"])
    assert row["can_edit"] and row["hr_comment"] == "Уточните, какой результат получился"
    edited = await client.patch(
        f"/api/thanks/{row['id']}", json={"text": LONG_TEXT + " Результат - без пени."}, headers=sender
    )
    assert edited.json()["status"] == "pending"
    assert (await client.get("/api/hr/thanks", headers=sender)).status_code == 403


async def test_manual_grant_and_concurrent_orders(client, as_user):
    hr = await as_user("orlova.e")
    newbie = await as_user("novikova.a")
    me = (await client.get("/api/me", headers=newbie)).json()
    assert (await client.get("/api/me/grains", headers=newbie)).json()["balance"] == 0
    bad = await client.post(
        "/api/hr/grains/manual",
        json={"employee_id": me["id"], "amount": 30, "reason": "Просто так"},
        headers=hr,
    )
    assert bad.status_code == 422
    grant = await client.post(
        "/api/hr/grains/manual",
        json={"employee_id": me["id"], "amount": 30, "reason": "Наставничество", "comment": "Тест"},
        headers=hr,
    )
    assert grant.status_code == 201 and grant.json()["author"] == "Орлова Елена Михайловна"
    journal = (await client.get("/api/hr/grains/manual", headers=hr)).json()
    assert any(g["id"] == grant.json()["id"] for g in journal["items"])

    shop = (await client.get("/api/merch", headers=newbie)).json()
    badge = next(i for i in shop["items"] if i["code"] == "badge")
    body = {"item_id": badge["id"], "site": "Пермь"}
    first, second = await asyncio.gather(
        client.post("/api/merch/orders", json=body, headers=newbie),
        client.post("/api/merch/orders", json=body, headers=newbie),
    )
    assert sorted([first.status_code, second.status_code]) == [201, 409]
    assert (await client.get("/api/me/grains", headers=newbie)).json()["balance"] == 0


async def test_team_dashboard_and_leaders(client, as_user):
    assert (await client.get("/api/team/dashboard", headers=await as_user("novikova.a"))).status_code == 403
    manager = await as_user("sidorov.a")
    board = (await client.get("/api/team/dashboard", headers=manager)).json()
    assert board["total"] >= 2
    missing = next(t for t in board["items"] if t["contribution_missing"])
    assert (
        await client.post(f"/api/team/thanks/{missing['id']}/request-clarification", headers=manager)
    ).status_code == 200
    assert (
        await client.post(f"/api/team/thanks/{missing['id']}/exclude", headers=manager)
    ).status_code == 200
    author = await as_user("gromova.t")
    assert any(
        n["type"] == "thanks"
        for n in (await client.get("/api/notifications", headers=author)).json()["items"]
    )
    fixed = await client.patch(f"/api/thanks/{missing['id']}", json={"text": LONG_TEXT}, headers=author)
    assert fixed.status_code == 200 and fixed.json()["contribution_missing"] is False

    kuz = next(m for m in board["members"] if m["employee"]["fio"].startswith("Кузнецов"))
    too_many = [
        {"employee_id": m["employee"]["id"], "justification": "Сильный вклад в квартал"}
        for m in board["members"]
    ] + [{"employee_id": kuz["employee"]["id"], "justification": "ещё раз"}]
    assert (
        await client.post("/api/team/leaders", json={"nominations": too_many}, headers=manager)
    ).status_code == 422
    sent = await client.post(
        "/api/team/leaders",
        json={
            "nominations": [
                {
                    "employee_id": kuz["employee"]["id"],
                    "justification": "Помог трём подразделениям закрыть сделки",
                }
            ]
        },
        headers=manager,
    )
    assert sent.status_code == 201, sent.text

    boss = await as_user("kovalev.n")
    pending = (await client.get("/api/approvals/leaders", headers=boss)).json()
    nomination = next(n for n in pending if n["employee"]["id"] == kuz["employee"]["id"])
    decided = await client.post(
        f"/api/approvals/leaders/{nomination['id']}", json={"decision": "approve"}, headers=boss
    )
    assert decided.json()[0]["status"] == "approved"
    profile = (await client.get(f"/api/employees/{kuz['employee']['id']}", headers=manager)).json()
    assert any(s["kind"] == "quarter" for s in profile["leader"])

    year = int(current_quarter()[:4])
    candidates = (
        await client.get("/api/approvals/year-candidates", params={"year": year}, headers=boss)
    ).json()
    assert any(c["employee"]["id"] == kuz["employee"]["id"] for c in candidates)
    chosen = (
        await client.post(
            "/api/approvals/year-leaders",
            json={"year": year, "employee_ids": [kuz["employee"]["id"]]},
            headers=boss,
        )
    ).json()
    assert next(c for c in chosen if c["employee"]["id"] == kuz["employee"]["id"])["is_year_leader"]


async def test_profiles(client, as_user):
    viewer = await as_user("kuznetsov.d")
    found = (await client.get("/api/employees", params={"q": "Иванов"}, headers=viewer)).json()
    ivanov = next(e for e in found if e["fio"].startswith("Иванов Пётр"))
    profile = (await client.get(f"/api/employees/{ivanov['id']}", headers=viewer)).json()
    assert profile["thanks_by_quarter"] and profile["balance"] is None
    assert profile["can_thank"] and profile["coffee"]["participant"]
    me = (await client.get("/api/me", headers=viewer)).json()
    own = (await client.get(f"/api/employees/{me['id']}", headers=viewer)).json()
    assert own["is_me"] and own["balance"] is not None and own["coffee"]["new_acquaintances"] >= 2


async def test_coffee_flow(client, as_user):
    kuz = await as_user("kuznetsov.d")
    state = (await client.get("/api/coffee/current", headers=kuz)).json()
    pair = state["pair"]
    assert pair["status"] == "scheduled" and pair["ask_met"] and pair["partner"]["fio"].startswith("Егорова")
    assert len((await client.get(f"/api/coffee/{pair['id']}/messages", headers=kuz)).json()) == 2
    outsider = await as_user("lebedeva.k")
    assert (await client.get(f"/api/coffee/{pair['id']}/messages", headers=outsider)).status_code == 404
    sent = await client.post(
        f"/api/coffee/{pair['id']}/messages", json={"text": "Спасибо за встречу!"}, headers=kuz
    )
    assert sent.status_code == 201

    done = (await client.post(f"/api/coffee/{pair['id']}/met", json={"met": True}, headers=kuz)).json()
    assert done["status"] == "done" and done["can_thank"]
    assert (
        await client.post(f"/api/coffee/{pair['id']}/messages", json={"text": "ещё"}, headers=kuz)
    ).status_code == 409
    thanks = await client.post(
        "/api/thanks", json={"coffee_pair_id": pair["id"], "reason": "values", "text": LONG_TEXT}, headers=kuz
    )
    assert thanks.status_code == 201, thanks.text
    assert thanks.json()["source"] == "coffee"

    newbie = await as_user("novikova.a")
    profile = await client.put(
        "/api/coffee/profile",
        json={"enabled": True, "format": "online", "interests": ["кино"]},
        headers=newbie,
    )
    assert profile.json()["enabled"]
    await client.put(
        "/api/coffee/profile", json={"enabled": True, "format": "online"}, headers=await as_user("nikitin.a")
    )
    assert (await client.post("/api/coffee/match", headers=newbie)).status_code == 403
    result = (await client.post("/api/coffee/match", headers=await as_user("sokolov.i"))).json()
    assert result["pairs"] >= 2
    current = (await client.get("/api/coffee/current", headers=newbie)).json()
    if current["pair"]:
        assert current["pair"]["partner"]["department"] != "Коммерческая дирекция"
        complaint = await client.post(
            f"/api/coffee/{current['pair']['id']}/complain",
            json={"text": "Не пришёл на встречу"},
            headers=newbie,
        )
        assert complaint.status_code == 200
        assert (await client.get("/api/coffee/complaints", headers=await as_user("orlova.e"))).json()[
            "total"
        ] >= 1

    proposed = (await client.get("/api/coffee/current", headers=await as_user("belov.k"))).json()
    if proposed["pair"] and proposed["pair"]["status"] == "proposed":
        moved = await client.post(
            f"/api/coffee/{proposed['pair']['id']}/propose-time",
            json={"meeting_at": datetime(2030, 1, 15, 9, tzinfo=UTC).isoformat()},
            headers=await as_user("belov.k"),
        )
        assert moved.json()["status"] == "scheduled"


async def test_modules_off(client, as_user):
    settings = get_settings()
    headers = await as_user("kuznetsov.d")
    settings.module_recognition = False
    settings.module_coffee = False
    try:
        assert (await client.get("/api/coffee/current", headers=headers)).status_code == 404
        assert (await client.get("/api/thanks/mine", headers=headers)).status_code == 404
        home = await client.get("/api/home", headers=headers)
        assert home.status_code == 200 and home.json()["secondary"] == []
        assert home.json()["modules"] == {"recognition": False, "coffee": False}
    finally:
        settings.module_recognition = True
        settings.module_coffee = True
    home = (await client.get("/api/home", headers=headers)).json()
    assert {c["kind"] for c in home["secondary"]} >= {"recognition", "coffee"}
