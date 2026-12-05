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
    recipients = (await client.get("/api/thanks/recipients", headers=sender)).json()
    assert any(
        row["employee"]["id"] == ticket["executor_id"] and row["ticket_id"] == ticket["id"]
        for row in recipients
    )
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
    # Согласованная благодарность с отметкой HR «Вклад не описан»: уточнять можно, пока она не выдана
    author = await as_user("gromova.t")
    lebedeva = (await client.get("/api/employees", params={"q": "Лебедева"}, headers=author)).json()[0]
    created = await client.post(
        "/api/thanks",
        json={"recipient_id": lebedeva["id"], "reason": "values", "text": LONG_TEXT + " Смена благодарит."},
        headers=author,
    )
    assert created.status_code == 201, created.text
    hr = await as_user("orlova.e")
    approved = await client.post(
        f"/api/hr/thanks/{created.json()['id']}/approve", json={"contribution_missing": True}, headers=hr
    )
    assert approved.status_code == 200
    board = (await client.get("/api/team/dashboard", headers=manager)).json()
    assert board["total"] >= 2
    missing = next(t for t in board["items"] if t["id"] == created.json()["id"])
    assert missing["contribution_missing"]
    assert (
        await client.post(f"/api/team/thanks/{missing['id']}/request-clarification", headers=manager)
    ).status_code == 200
    assert (
        await client.post(f"/api/team/thanks/{missing['id']}/exclude", headers=manager)
    ).status_code == 200
    assert any(
        n["type"] == "thanks"
        for n in (await client.get("/api/notifications", headers=author)).json()["items"]
    )
    fixed = await client.patch(f"/api/thanks/{missing['id']}", json={"text": LONG_TEXT}, headers=author)
    assert fixed.status_code == 200 and fixed.json()["contribution_missing"] is False
    # Новый текст снова проверяет HR
    assert fixed.json()["status"] == "pending"
    queue = (await client.get("/api/hr/thanks", params={"limit": 200}, headers=hr)).json()["items"]
    assert any(t["id"] == missing["id"] for t in queue)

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
    """КП-6: включение -> пара -> время -> встреча -> отзыв."""
    from datetime import timedelta, timezone

    kuz = await as_user("kuznetsov.d")
    state = (await client.get("/api/coffee/current", headers=kuz)).json()
    pair = state["pair"]
    assert pair["status"] == "scheduled" and pair["ask_met"] and pair["partner"]["fio"].startswith("Егорова")
    assert state["hint"] == "Встреча состоялась? Отметьте результат"
    assert len((await client.get(f"/api/coffee/{pair['id']}/messages", headers=kuz)).json()) == 2
    outsider = await as_user("lebedeva.k")
    assert (await client.get(f"/api/coffee/{pair['id']}/messages", headers=outsider)).status_code == 404
    sent = await client.post(
        f"/api/coffee/{pair['id']}/messages", json={"text": "Спасибо за встречу!"}, headers=kuz
    )
    assert sent.status_code == 201

    done = (await client.post(f"/api/coffee/{pair['id']}/met", json={"met": True}, headers=kuz)).json()
    assert done["status"] == "done" and done["can_thank"]
    # Завершённая пара на главной - подсказка «Поблагодарите», а не имя уже прошедшей встречи
    home = (await client.get("/api/home", headers=kuz)).json()
    coffee_card = next(card for card in home["secondary"] if card["kind"] == "coffee")
    assert coffee_card["text"] == "Встреча состоялась. Поблагодарите коллегу, если было полезно"
    assert (
        await client.post(f"/api/coffee/{pair['id']}/met", json={"met": False}, headers=kuz)
    ).status_code == 409
    # Второй участник отвечает после первого; его «нет» не отменяет состоявшуюся встречу
    egorova = await as_user("egorova.n")
    late = (await client.get("/api/coffee/current", headers=egorova)).json()["pair"]
    assert late["id"] == pair["id"] and late["ask_met"] and late["can_thank"]
    late = (await client.post(f"/api/coffee/{pair['id']}/met", json={"met": False}, headers=egorova)).json()
    assert late["status"] == "done" and late["my_answer"] is False and not late["ask_met"]
    assert (
        await client.post(f"/api/coffee/{pair['id']}/messages", json={"text": "ещё"}, headers=kuz)
    ).status_code == 409
    thanks = await client.post(
        "/api/thanks", json={"coffee_pair_id": pair["id"], "reason": "values", "text": LONG_TEXT}, headers=kuz
    )
    assert thanks.status_code == 201, thanks.text
    assert thanks.json()["source"] == "coffee"

    # Новый участник. Состав такой, что пары находятся при любом перемешивании: Лебедева - единственная
    # коллега Новиковой по подразделению, онлайн остаются четыре разных подразделения, на площадке -
    # по двое из разных подразделений в Перми (Петрова, Никитин) и в Березниках (Громова, Павлов)
    await client.put("/api/coffee/profile", json={"enabled": False}, headers=outsider)
    newbie = await as_user("novikova.a")
    profile = await client.put(
        "/api/coffee/profile",
        json={"enabled": True, "format": "online", "interests": ["кино"]},
        headers=newbie,
    )
    assert profile.json()["enabled"]
    await client.put(
        "/api/coffee/profile", json={"enabled": True, "format": "onsite"}, headers=await as_user("nikitin.a")
    )
    assert (await client.post("/api/coffee/match", headers=newbie)).status_code == 403
    result = (await client.post("/api/coffee/match", headers=await as_user("sokolov.i"))).json()
    assert result == {"pairs": 4, "unmatched": 0, "expired": 0}
    for login, partner_fio in (("petrova.m", "Никитин"), ("gromova.t", "Павлов")):
        onsite = (await client.get("/api/coffee/current", headers=await as_user(login))).json()["pair"]
        assert onsite["format"] == "onsite" and onsite["partner"]["fio"].startswith(partner_fio)

    current = (await client.get("/api/coffee/current", headers=newbie)).json()
    newbie_pair = current["pair"]
    assert newbie_pair["status"] == "proposed" and current["hint"] == "Предложите время встречи"
    assert newbie_pair["partner"]["department"] != "Коммерческая дирекция"
    online = {"Белова": "belova.o", "Иванов": "ivanov.p", "Белов": "belov.k"}
    partner_login = online[newbie_pair["partner"]["fio"].split()[0]]
    partner = await as_user(partner_login)
    seen = (await client.get("/api/coffee/current", headers=partner)).json()["pair"]
    assert seen["id"] == newbie_pair["id"]

    pair_url = f"/api/coffee/{newbie_pair['id']}"
    assert (await client.post(f"{pair_url}/met", json={"met": True}, headers=newbie)).status_code == 409
    # Значение поля datetime-local без часового пояса - понятная ошибка, а не 500
    naive = await client.post(
        f"{pair_url}/propose-time", json={"meeting_at": "2030-01-15T09:00"}, headers=newbie
    )
    assert naive.status_code == 422
    meeting = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=30)
    perm_time = meeting.astimezone(timezone(timedelta(hours=5)))
    moved = await client.post(
        f"{pair_url}/propose-time", json={"meeting_at": perm_time.isoformat()}, headers=newbie
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["status"] == "scheduled"
    assert datetime.fromisoformat(moved.json()["meeting_at"]) == meeting
    notes = (await client.get("/api/notifications", headers=partner)).json()["items"]
    # Время в уведомлении - по часовому поясу площадок (UTC+5), а не в UTC
    assert any(f"{perm_time:%d.%m %H:%M} (UTC+5)" in (n["body"] or "") for n in notes)
    seen = (await client.get("/api/coffee/current", headers=partner)).json()["pair"]
    assert seen["meeting_at"] and not seen["proposed_by_me"] and seen["ask_met"]

    met = (await client.post(f"{pair_url}/met", json={"met": True}, headers=newbie)).json()
    assert met["status"] == "done" and met["can_thank"] and met["my_answer"] is True
    assert (await client.get("/api/coffee/profile", headers=newbie)).json()["new_acquaintances"] == 1
    seen = (await client.get("/api/coffee/current", headers=partner)).json()["pair"]
    assert seen["status"] == "done" and seen["can_thank"]
    thanks = await client.post(
        "/api/thanks",
        json={"coffee_pair_id": newbie_pair["id"], "reason": "values", "text": LONG_TEXT},
        headers=newbie,
    )
    assert thanks.status_code == 201, thanks.text
    assert thanks.json()["source"] == "coffee"
    assert thanks.json()["recipient"]["id"] == newbie_pair["partner"]["id"]

    complaint = await client.post(
        f"{pair_url}/complain", json={"text": "Коллега опоздал на полчаса"}, headers=newbie
    )
    assert complaint.status_code == 200
    hr = await as_user("orlova.e")
    assert (await client.get("/api/coffee/complaints", headers=hr)).json()["total"] >= 1
    hr_notes = (await client.get("/api/notifications", headers=hr)).json()["items"]
    assert any(
        n["payload"].get("url") == "/hr/queue" and n["payload"].get("pair_id") == newbie_pair["id"]
        for n in hr_notes
    )
    # По паре с жалобой поздний ответ коллеги итог уже не меняет
    assert not (await client.get("/api/coffee/current", headers=partner)).json()["pair"]["ask_met"]
    assert (await client.post(f"{pair_url}/met", json={"met": False}, headers=partner)).status_code == 409

    others = [login for login in online.values() if login != partner_login]
    first, second = await as_user(others[0]), await as_user(others[1])
    other = (await client.get("/api/coffee/current", headers=first)).json()["pair"]
    assert other["status"] == "proposed"
    assert (await client.get("/api/coffee/current", headers=second)).json()["pair"]["id"] == other["id"]
    later = (
        await client.post(
            f"/api/coffee/{other['id']}/propose-time",
            json={"meeting_at": "2030-01-15T14:00:00+05:00"},
            headers=first,
        )
    ).json()
    assert later["status"] == "scheduled"
    assert datetime.fromisoformat(later["meeting_at"]) == datetime(2030, 1, 15, 9, tzinfo=UTC)
    # До времени встречи ответить «Встреча состоялась?» нельзя
    assert (
        await client.post(f"/api/coffee/{other['id']}/met", json={"met": True}, headers=second)
    ).status_code == 409


async def make_coffee_pair(a: str, b: str, **fields) -> int:
    """Пара напрямую в БД: сценарии ответов не зависят от случайного подбора."""
    from sqlalchemy import select

    from portal.clock import utcnow
    from portal.db import session_factory
    from portal.models import CoffeePair, Employee

    async with session_factory()() as session:
        ids = dict(
            (
                await session.execute(
                    select(Employee.ad_login, Employee.id).where(Employee.ad_login.in_([a, b]))
                )
            ).all()
        )
        now = utcnow()
        pair = CoffeePair(
            period=now.date().isoformat(),
            employee_a=ids[a],
            employee_b=ids[b],
            format="online",
            created_at=now,
            updated_at=now,
            **fields,
        )
        session.add(pair)
        await session.commit()
        return pair.id


async def test_coffee_second_answer(client, as_user):
    """Первое «нет» закрывает пару, но второй участник ещё может ответить «да»."""
    from datetime import timedelta

    passed = datetime.now(UTC) - timedelta(hours=2)
    pair_id = await make_coffee_pair("volkov.s", "fedorov.v", status="scheduled", meeting_at=passed)
    volkov, fedorov = await as_user("volkov.s"), await as_user("fedorov.v")
    no = (await client.post(f"/api/coffee/{pair_id}/met", json={"met": False}, headers=volkov)).json()
    assert no["status"] == "skipped" and no["my_answer"] is False and not no["can_thank"]
    state = (await client.get("/api/coffee/current", headers=fedorov)).json()
    assert state["pair"]["id"] == pair_id and state["pair"]["ask_met"]
    # Ответ пришёл раньше фоновой рассылки: коллеге вопрос уходит сразу
    notes = (await client.get("/api/notifications", headers=fedorov)).json()["items"]
    assert [n for n in notes if n["payload"].get("ask_met") and n["payload"]["pair_id"] == pair_id]
    assert state["hint"].startswith("Коллега отметил, что встреча не состоялась")
    yes = (await client.post(f"/api/coffee/{pair_id}/met", json={"met": True}, headers=fedorov)).json()
    assert yes["status"] == "done" and yes["can_thank"]
    assert (await client.get("/api/coffee/current", headers=volkov)).json()["pair"]["can_thank"]
    assert (await client.get("/api/coffee/profile", headers=fedorov)).json()["new_acquaintances"] == 1
    assert (
        await client.post(f"/api/coffee/{pair_id}/met", json={"met": True}, headers=volkov)
    ).status_code == 409

    # Пропущенную встречу ответом не переоткрыть
    skipped_id = await make_coffee_pair("zaitseva.o", "morozov.i", status="scheduled", meeting_at=passed)
    zaitseva, morozov = await as_user("zaitseva.o"), await as_user("morozov.i")
    assert (await client.post(f"/api/coffee/{skipped_id}/skip", headers=zaitseva)).status_code == 200
    assert (
        await client.post(f"/api/coffee/{skipped_id}/met", json={"met": True}, headers=morozov)
    ).status_code == 409
    assert (await client.get("/api/coffee/current", headers=morozov)).json()["pair"] is None


async def test_coffee_met_question(client, as_user):
    """После времени встречи обоим участникам - вопрос «Встреча состоялась?», один раз."""
    from datetime import timedelta

    from sqlalchemy import select

    from portal.db import session_factory
    from portal.integrations.mail.provider import set_mail_sender
    from portal.integrations.mail.stub_client import StubMailSender
    from portal.models import CoffeeProfile, Employee
    from portal.services.coffee import ask_met_followup

    now = datetime.now(UTC)
    pair_id = await make_coffee_pair(
        "orlova.e", "sidorov.a", status="scheduled", meeting_at=now - timedelta(hours=2)
    )
    future_id = await make_coffee_pair(
        "kovalev.n", "sokolov.i", status="scheduled", meeting_at=now + timedelta(days=1)
    )
    # Орлова выбрала канал «почта»: вопрос приходит ей ещё и письмом
    async with session_factory()() as session:
        orlova = await session.scalar(select(Employee).where(Employee.ad_login == "orlova.e"))
        profile = await session.get(CoffeeProfile, orlova.id)
        if profile is None:
            profile = CoffeeProfile(employee_id=orlova.id)
            session.add(profile)
        channel, profile.channel = profile.channel or "portal", "email"
        await session.commit()
    stub = StubMailSender()
    set_mail_sender(stub)
    try:
        runs = []
        for _ in range(2):
            async with session_factory()() as session:
                runs.append(await ask_met_followup(session))
    finally:
        set_mail_sender(None)
        async with session_factory()() as session:
            (await session.get(CoffeeProfile, orlova.id)).channel = channel
            await session.commit()
    assert runs[0]["asked"] >= 1 and runs[1] == {"asked": 0}
    letters = [m for m in stub.outbox if m.to == "orlova.e@example.local"]
    assert [m.subject for m in letters] == ["Встреча состоялась?"]
    assert not any(m.to == "sidorov.a@example.local" for m in stub.outbox)

    # Карточка на главной тоже задаёт вопрос, а не показывает имя пары
    home = (await client.get("/api/home", headers=await as_user("sidorov.a"))).json()
    coffee_card = next(c for c in home["secondary"] if c["kind"] == "coffee")
    assert coffee_card["text"] == "Встреча состоялась? Отметьте результат"

    async def questions(login: str) -> list[dict]:
        notes = (await client.get("/api/notifications", headers=await as_user(login))).json()["items"]
        return [n for n in notes if n["payload"].get("ask_met")]

    for login in ("orlova.e", "sidorov.a"):
        asked = [n for n in await questions(login) if n["payload"]["pair_id"] == pair_id]
        assert len(asked) == 1
        assert asked[0]["title"] == "Встреча состоялась?" and asked[0]["payload"]["url"] == "/coffee"
    assert not any(n["payload"]["pair_id"] == future_id for n in await questions("kovalev.n"))


async def test_coffee_match_one_at_a_time(client, as_user):
    """Ручной и плановый подбор не идут параллельно: у сотрудника не бывает двух активных пар."""
    from datetime import timedelta

    from sqlalchemy import func, select, update

    from portal.db import session_factory
    from portal.models import ACTIVE_PAIR_STATUSES, CoffeePair
    from portal.services.coffee import MATCH_LOCK_ID, match

    admin = await as_user("sokolov.i")
    async with session_factory()() as holder:
        await holder.execute(select(func.pg_advisory_xact_lock(MATCH_LOCK_ID)))
        assert (await client.post("/api/coffee/match", headers=admin)).status_code == 409
        await holder.rollback()

    # Закрываем текущие пары напрямую, чтобы подборам нечего было закрывать и они сразу брали кандидатов.
    # Подбор «через год»: у всех участников снова подошёл срок
    async with session_factory()() as session:
        await session.execute(
            update(CoffeePair).where(CoffeePair.status.in_(ACTIVE_PAIR_STATUSES)).values(status="expired")
        )
        await session.commit()
    later = datetime.now(UTC) + timedelta(days=400)

    async def run() -> dict:
        async with session_factory()() as session:
            return await match(session, now=later)

    results = await asyncio.gather(run(), run())
    assert sorted(r["pairs"] for r in results)[0] == 0
    assert sum(r["pairs"] for r in results) >= 4
    async with session_factory()() as session:
        rows = (
            await session.execute(
                select(CoffeePair.employee_a, CoffeePair.employee_b).where(
                    CoffeePair.status.in_(ACTIVE_PAIR_STATUSES)
                )
            )
        ).all()
    members = [employee for row in rows for employee in row]
    assert len(members) == len(set(members))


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


async def test_coffee_match_excludes_one_department_root():
    """Пара не составляется внутри одного департамента, даже если отделы разные.

    Признание блокирует благодарность на уровне THANKS_DEPARTMENT_LEVEL (например, «Финансовая
    дирекция»), поэтому кофе не должен сводить коллег из её разных отделов: иначе после встречи
    кнопки «Поблагодарить коллегу» не будет.
    """
    from sqlalchemy import delete, select, update

    from portal.db import session_factory
    from portal.models import CoffeeProfile, Employee
    from portal.services.coffee import match
    from portal.services.recognition import department_map

    async with session_factory()() as session:
        # Два разных отдела одного департамента: на уровне признания это одно подразделение
        by_root: dict[int, list[int]] = {}
        for department_id, root_id in (await department_map(session)).items():
            by_root.setdefault(root_id, []).append(department_id)
        department_a, department_b = next(ids for ids in by_root.values() if len(ids) >= 2)[:2]

        profiles = (await session.scalars(select(CoffeeProfile))).all()
        enabled_before = {profile.employee_id: profile.enabled for profile in profiles}
        await session.execute(update(CoffeeProfile).values(enabled=False))
        first = Employee(
            ad_login="coffeetest.fin1",
            fio="Тестов Тест Первый",
            position="Специалист",
            department_id=department_a,
            business_unit="UH",
            site="Пермь",
            is_active=True,
        )
        second = Employee(
            ad_login="coffeetest.fin2",
            fio="Тестов Тест Второй",
            position="Специалист",
            department_id=department_b,
            business_unit="UH",
            site="Пермь",
            is_active=True,
        )
        session.add_all([first, second])
        await session.flush()
        session.add_all(
            [
                CoffeeProfile(employee_id=first.id, enabled=True, frequency="monthly", format="online"),
                CoffeeProfile(employee_id=second.id, enabled=True, frequency="monthly", format="online"),
            ]
        )
        await session.commit()
        test_ids = (first.id, second.id)

    try:
        async with session_factory()() as session:
            result = await match(session)
        assert result["pairs"] == 0
        assert result["unmatched"] == 2
    finally:
        async with session_factory()() as session:
            await session.execute(delete(Employee).where(Employee.id.in_(test_ids)))
            for employee_id, enabled in enabled_before.items():
                await session.execute(
                    update(CoffeeProfile)
                    .where(CoffeeProfile.employee_id == employee_id)
                    .values(enabled=enabled)
                )
            await session.commit()
