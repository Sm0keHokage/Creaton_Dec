"""Признание: границы команды руководителя, выбор лидеров, уточнение благодарностей, департамент по иерархии,
отметки накруток на БД, закрытие квартала, настройки мерча. Нужна PostgreSQL."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select, update

from portal.config import get_settings
from portal.db import session_factory
from portal.models import AuditLog, Employee, LeaderNomination, MerchItem, MerchOrder, Thanks
from portal.services.merch import import_merch
from portal.services.recognition import (
    SAME_DEPARTMENT_MESSAGE,
    TEMPLATES,
    _flag_counterpart,
    compute_flags,
    current_quarter,
    previous_quarter,
)

pytestmark = pytest.mark.usefixtures("database")

TEXT = (
    "Коллега за выходные перенёс архив договоров в новую систему и проверил каждую карточку клиента. "
    "В понедельник отдел продаж работал без простоя и не потерял ни одной заявки."
)


@pytest.fixture
async def team(client):
    """В Коммерческой дирекции у Сидорова появляется руководитель группы с подчинёнными:
    lead -> s1, s2, s4; s1 -> s3. После теста сотрудники удаляются вместе со своими данными."""
    async with session_factory()() as session:
        people = {e.ad_login: e for e in (await session.scalars(select(Employee))).all()}
        boss = people["sidorov.a"]

        def person(login: str, fio: str, manager_id: int) -> Employee:
            row = Employee(
                ad_login=login,
                fio=fio,
                position="Менеджер группы",
                department_id=boss.department_id,
                manager_id=manager_id,
                business_unit="UH",
                site="Пермь",
                is_active=True,
            )
            session.add(row)
            return row

        lead = person("rectest.lead", "Ёлкин Тимур Лидович", boss.id)
        await session.flush()
        s1, s2, s4 = (person(f"rectest.sub{i}", f"Ёлкина Тест {i}", lead.id) for i in (1, 2, 4))
        await session.flush()
        s3 = person("rectest.sub3", "Ёлкина Тест 3", s1.id)
        await session.commit()
        ids = {
            "boss": boss.id,
            "lead": lead.id,
            "s1": s1.id,
            "s2": s2.id,
            "s3": s3.id,
            "s4": s4.id,
            "kuznetsov": people["kuznetsov.d"].id,
            "belova_dept": people["belova.o"].department_id,
        }
    yield ids
    async with session_factory()() as session:
        await session.execute(delete(Employee).where(Employee.ad_login.like("rectest.%")))
        await session.commit()


def nominations(*employee_ids: int) -> dict:
    return {
        "nominations": [{"employee_id": e, "justification": "Сильный вклад в квартал"} for e in employee_ids]
    }


async def members(client, headers: dict) -> set[int]:
    board = (await client.get("/api/team/dashboard", headers=headers)).json()
    return {m["employee"]["id"] for m in board["members"]}


async def test_team_is_own_branch_only(client, as_user, team):
    lead = await as_user("rectest.lead")
    assert await members(client, lead) == {team[k] for k in ("s1", "s2", "s3", "s4")}
    assert await members(client, await as_user("rectest.sub1")) == {team["s3"]}
    boss = await as_user("sidorov.a")
    assert {team["lead"], team["s1"], team["s3"], team["kuznetsov"]} <= await members(client, boss)

    # Начальника и коллегу из соседней ветки руководитель группы не выдвигает
    for employee_id in (team["boss"], team["kuznetsov"]):
        response = await client.post("/api/team/leaders", json=nominations(employee_id), headers=lead)
        assert response.status_code == 422
    async with session_factory()() as session:
        peer_thanks = await session.scalar(
            select(Thanks.id).where(
                Thanks.recipient_id == team["kuznetsov"], Thanks.status.in_(("approved", "released"))
            )
        )
    assert peer_thanks is not None
    for action in ("exclude", "request-clarification"):
        response = await client.post(f"/api/team/thanks/{peer_thanks}/{action}", headers=lead)
        assert response.status_code == 404

    # Выдвижение самого утверждающего (из старых данных) он не утверждает и не видит в кандидатах года
    async with session_factory()() as session:
        row = LeaderNomination(
            quarter=current_quarter(),
            manager_id=team["lead"],
            employee_id=team["boss"],
            justification="Выдвижение из старых данных",
            status="sent",
            approver_id=team["boss"],
        )
        session.add(row)
        await session.commit()
        nomination_id = row.id
    decided = await client.post(
        f"/api/approvals/leaders/{nomination_id}", json={"decision": "approve"}, headers=boss
    )
    assert decided.status_code == 403
    async with session_factory()() as session:
        await session.execute(
            update(LeaderNomination).where(LeaderNomination.id == nomination_id).values(status="approved")
        )
        await session.commit()
    year = int(current_quarter()[:4])
    candidates = (
        await client.get("/api/approvals/year-candidates", params={"year": year}, headers=boss)
    ).json()
    assert all(c["employee"]["id"] != team["boss"] for c in candidates)
    chosen = await client.post(
        "/api/approvals/year-leaders", json={"year": year, "employee_ids": [team["boss"]]}, headers=boss
    )
    assert chosen.status_code == 422


async def test_returned_leader_can_be_replaced(client, as_user, team):
    lead, boss = await as_user("rectest.lead"), await as_user("sidorov.a")

    async def nominate(*keys: str):
        body = nominations(*(team[k] for k in keys))
        return await client.post("/api/team/leaders", json=body, headers=lead)

    sent = await nominate("s1", "s2")
    assert sent.status_code == 201, sent.text
    by_employee = {n["employee"]["id"]: n["id"] for n in sent.json()}
    notes = (await client.get("/api/notifications", headers=boss)).json()["items"]
    assert any(n["type"] == "leaders" and n["payload"].get("url") == "/team/leaders" for n in notes)

    async def decide(employee_key: str, decision: str) -> None:
        response = await client.post(
            f"/api/approvals/leaders/{by_employee[team[employee_key]]}",
            json={"decision": decision, "comment": "Решение по кандидату"},
            headers=boss,
        )
        assert response.status_code == 200, response.text

    await decide("s1", "approve")
    await decide("s2", "return")

    # Утверждённого повторно не выдвигают, а вместе с ним лимит 3 на квартал
    assert (await nominate("s1")).status_code == 422
    assert (await nominate("s2", "s3", "s4")).status_code == 422
    replaced = await nominate("s3")
    assert replaced.status_code == 201, replaced.text
    by_employee.update({n["employee"]["id"]: n["id"] for n in replaced.json()})

    params = {"quarter": current_quarter()}
    mine = (await client.get("/api/team/leaders", params=params, headers=lead)).json()
    assert {n["employee"]["id"]: n["status"] for n in mine} == {team["s1"]: "approved", team["s3"]: "sent"}
    assert next(n for n in mine if n["employee"]["id"] == team["s1"])["id"] == by_employee[team["s1"]]
    profile = (await client.get(f"/api/employees/{team['s1']}", headers=lead)).json()
    assert any(s["kind"] == "quarter" for s in profile["leader"])

    await decide("s3", "approve")
    last = await nominate("s4")
    assert last.status_code == 201
    by_employee.update({n["employee"]["id"]: n["id"] for n in last.json()})
    await decide("s4", "approve")
    assert (await nominate("s2")).status_code == 409


async def _approved_thanks(client, as_user, recipient_id: int, contribution_missing: bool = True) -> int:
    sender = await as_user("belova.o")
    created = await client.post(
        "/api/thanks",
        json={"recipient_id": recipient_id, "reason": "values", "text": f"{TEXT} {uuid4().hex}"},
        headers=sender,
    )
    assert created.status_code == 201, created.text
    hr = await as_user("orlova.e")
    approved = await client.post(
        f"/api/hr/thanks/{created.json()['id']}/approve",
        json={"contribution_missing": contribution_missing},
        headers=hr,
    )
    assert approved.status_code == 200, approved.text
    return created.json()["id"]


async def test_clarified_thanks_goes_back_to_hr(client, as_user, team):
    lead, author, hr = await as_user("rectest.lead"), await as_user("belova.o"), await as_user("orlova.e")
    described = await _approved_thanks(client, as_user, team["s1"], contribution_missing=False)
    clarify = await client.post(f"/api/team/thanks/{described}/request-clarification", headers=lead)
    assert clarify.status_code == 409

    thanks_id = await _approved_thanks(client, as_user, team["s2"])
    clarify = await client.post(f"/api/team/thanks/{thanks_id}/request-clarification", headers=lead)
    assert clarify.status_code == 200
    # Уточнение по правилу ФТ-30 не перепроверяется: получатель мог перейти в подразделение отправителя
    async with session_factory()() as session:
        await session.execute(
            update(Employee).where(Employee.id == team["s2"]).values(department_id=team["belova_dept"])
        )
        await session.commit()
    sent = (await client.get("/api/thanks/mine", params={"limit": 100}, headers=author)).json()["items"]
    assert next(t for t in sent if t["id"] == thanks_id)["can_edit"]
    # Текст, повторяющий шаблон, снова получает отметку и уходит на согласование HR
    template = TEMPLATES[0] + " Спасибо!"
    edited = await client.patch(f"/api/thanks/{thanks_id}", json={"text": template}, headers=author)
    assert edited.status_code == 200, edited.text
    assert edited.json()["status"] == "pending" and edited.json()["contribution_missing"] is False
    queue = (await client.get("/api/hr/thanks", params={"limit": 200}, headers=hr)).json()["items"]
    row = next(t for t in queue if t["id"] == thanks_id)
    assert "duplicate_text" in {f["code"] for f in row["flags"]}
    async with session_factory()() as session:
        edit = await session.scalar(
            select(AuditLog).where(AuditLog.action == "thanks_edit", AuditLog.entity_id == str(thanks_id))
        )
        assert edit is not None and edit.data["status_before"] == "approved"
    assert (
        await client.patch(f"/api/thanks/{thanks_id}", json={"text": TEXT}, headers=author)
    ).status_code == 400

    # Выданную благодарность не уточняют, но её можно не учитывать при выборе лидеров
    released = await _approved_thanks(client, as_user, team["s4"])
    async with session_factory()() as session:
        await session.execute(
            update(Thanks)
            .where(Thanks.id == released)
            .values(status="released", released_at=datetime.now(UTC), clarification_requested=True)
        )
        await session.commit()
    clarify = await client.post(f"/api/team/thanks/{released}/request-clarification", headers=lead)
    assert clarify.status_code == 409
    assert (await client.post(f"/api/team/thanks/{released}/exclude", headers=lead)).status_code == 200
    # Запрос уточнения из старых данных не открывает правку выданной благодарности
    assert (
        await client.patch(f"/api/thanks/{released}", json={"text": TEXT + " Уточнение."}, headers=author)
    ).status_code == 400


async def test_resend_after_return_checks_department(client, as_user, team):
    author, hr = await as_user("belova.o"), await as_user("orlova.e")
    created = await client.post(
        "/api/thanks",
        json={"recipient_id": team["s3"], "reason": "values", "text": f"{TEXT} {uuid4().hex}"},
        headers=author,
    )
    assert created.status_code == 201, created.text
    thanks_id = created.json()["id"]
    returned = await client.post(
        f"/api/hr/thanks/{thanks_id}/return", json={"comment": "Опишите результат"}, headers=hr
    )
    assert returned.status_code == 200
    async with session_factory()() as session:
        await session.execute(
            update(Employee).where(Employee.id == team["s3"]).values(department_id=team["belova_dept"])
        )
        await session.commit()
    edited = await client.patch(
        f"/api/thanks/{thanks_id}", json={"text": TEXT + " Итог - без простоя."}, headers=author
    )
    assert edited.status_code == 400 and edited.json()["detail"] == SAME_DEPARTMENT_MESSAGE
    sent = (await client.get("/api/thanks/mine", params={"limit": 100}, headers=author)).json()["items"]
    assert next(t for t in sent if t["id"] == thanks_id)["status"] == "returned"


async def test_department_is_taken_from_hierarchy(client, as_user):
    """МСФО и ОЦО - отделы одной Финансовой дирекции."""

    async def check(headers: dict, recipient_id: int) -> dict:
        body = {"recipient_id": recipient_id, "text": TEXT}
        return (await client.post("/api/thanks/check", json=body, headers=headers)).json()

    volkov = await as_user("volkov.s")
    pavlov = (await client.get("/api/employees", params={"q": "Павлов Роман"}, headers=volkov)).json()[0]
    assert (await check(volkov, pavlov["id"]))["blocked_message"] == SAME_DEPARTMENT_MESSAGE
    created = await client.post(
        "/api/thanks", json={"recipient_id": pavlov["id"], "reason": "values", "text": TEXT}, headers=volkov
    )
    assert created.status_code == 400
    profile = (await client.get(f"/api/employees/{pavlov['id']}", headers=volkov)).json()
    assert not profile["can_thank"] and profile["thank_blocked_message"] == SAME_DEPARTMENT_MESSAGE

    director = await as_user("morozov.i")
    found = await client.get("/api/employees", params={"q": "Егорова Наталья"}, headers=director)
    own = await check(director, found.json()[0]["id"])
    assert own["blocked_message"] is None
    assert [r["code"] for r in own["allowed_reasons"]] == ["team_improvement"]
    assert (await check(director, pavlov["id"]))["blocked_message"] == SAME_DEPARTMENT_MESSAGE

    settings = get_settings()
    level = settings.thanks_department_level
    settings.thanks_department_level = 2
    try:
        assert (await check(volkov, pavlov["id"]))["blocked_message"] is None
    finally:
        settings.thanks_department_level = level


async def test_flags_on_database(client):
    """Отметки ФТ-44 на настоящих запросах: квартал и день из будущего не пересекаются с другими данными."""
    settings = get_settings()
    day = datetime(2099, 1, 1, 10, tzinfo=UTC)
    async with session_factory()() as session:
        ids = {e.ad_login: e.id for e in (await session.scalars(select(Employee))).all()}

        def thanks(sender: str, recipient: str, status: str = "pending", created: datetime = day) -> Thanks:
            return Thanks(
                sender_id=ids[sender],
                recipient_id=ids[recipient],
                reason="values",
                text=" ".join(uuid4().hex for _ in range(4)),
                source="profile",
                quarter="2099-Q1",
                status=status,
                flags=[],
                created_at=created,
            )

        async def codes(row: Thanks) -> set[str]:
            return {f["code"] for f in await compute_flags(session, row)}

        try:
            # Пара: отклонённые не считаются, отмечается благодарность сверх порога
            session.add_all(
                [thanks("volkov.s", "belov.k") for _ in range(settings.thanks_pair_limit - 1)]
                + [thanks("volkov.s", "belov.k", status="rejected")]
            )
            await session.flush()
            assert "pair_limit" not in await codes(thanks("volkov.s", "belov.k"))
            # Сохранённая запись не считает сама себя (повторная проверка после правки)
            saved = thanks("volkov.s", "belov.k")
            session.add(saved)
            await session.flush()
            assert "pair_limit" not in await codes(saved)
            assert "pair_limit" in await codes(thanks("volkov.s", "belov.k"))

            # День: шестая за сутки отмечается, следующие сутки считаются отдельно
            recipients = ["ivanov.p", "gromova.t", "zaitseva.o", "nikitin.a", "fedorov.v", "orlova.e"]
            session.add_all([thanks("pavlov.r", r) for r in recipients[: settings.thanks_daily_limit - 1]])
            session.add(thanks("pavlov.r", "sokolov.i", created=day + timedelta(days=1, hours=-10)))
            await session.flush()
            assert "daily_limit" not in await codes(thanks("pavlov.r", "kovalev.n"))
            session.add(thanks("pavlov.r", recipients[settings.thanks_daily_limit - 1]))
            await session.flush()
            assert "daily_limit" in await codes(thanks("pavlov.r", "kovalev.n"))

            # Взаимные: отметка у обеих сторон, отклонённая встречная не в счёт
            first = thanks("nikitin.a", "gromova.t")
            session.add_all([first, thanks("zaitseva.o", "belova.o", status="rejected")])
            await session.flush()
            answer = thanks("gromova.t", "nikitin.a")
            answer.flags = await compute_flags(session, answer)
            assert "mutual" in {f["code"] for f in answer.flags}
            session.add(answer)
            await session.flush()
            await _flag_counterpart(session, answer)
            assert "mutual" in {f["code"] for f in first.flags}
            assert "mutual" not in await codes(thanks("belova.o", "zaitseva.o"))
        finally:
            await session.rollback()


async def test_hide_from_feed(client, as_user):
    owner = await as_user("belov.k")
    me = (await client.get("/api/me", headers=owner)).json()
    viewer = await as_user("kuznetsov.d")

    async def feed() -> tuple[int, list[dict]]:
        page = (await client.get("/api/feed", params={"limit": 100}, headers=viewer)).json()
        return page["total"], [t for t in page["items"] if t["recipient"]["id"] == me["id"]]

    total, own = await feed()
    assert own
    try:
        await client.patch("/api/me/settings", json={"hide_from_feed": True}, headers=owner)
        hidden_total, hidden = await feed()
        assert hidden == [] and hidden_total == total - len(own)
        profile = (await client.get(f"/api/employees/{me['id']}", headers=viewer)).json()
        assert profile["thanks_by_quarter"]
        received = (
            await client.get("/api/thanks/mine", params={"direction": "received"}, headers=owner)
        ).json()
        assert received["total"] >= len(own)
    finally:
        await client.patch("/api/me/settings", json={"hide_from_feed": False}, headers=owner)
    assert (await feed())[1]


async def test_quarter_close_rules_and_audit(client, as_user):
    hr = await as_user("orlova.e")
    assert (await client.post("/api/hr/quarters/2099-Q1/close", headers=hr)).status_code == 422
    settings = get_settings()
    settings.auth_mode = "header"
    try:
        early = await client.post(f"/api/hr/quarters/{current_quarter()}/close", headers=hr)
        assert early.status_code == 409
    finally:
        settings.auth_mode = "demo"
    past = previous_quarter(current_quarter())
    closed = await client.post(f"/api/hr/quarters/{past}/close", headers=hr)
    assert closed.status_code == 200, closed.text
    me = (await client.get("/api/me", headers=hr)).json()
    async with session_factory()() as session:
        entry = await session.scalar(
            select(AuditLog)
            .where(AuditLog.action == "quarter_close", AuditLog.entity_id == past)
            .order_by(AuditLog.id.desc())
        )
    assert entry is not None and entry.actor_id == me["id"] and entry.data["early"] is False


async def test_reasons_schema(client, as_user):
    headers = await as_user("kuznetsov.d")
    reasons = (await client.get("/api/thanks/reasons", headers=headers)).json()
    assert len(reasons["reasons"]) == 6 and reasons["manager_reason"]["code"] == "team_improvement"
    assert reasons["min_chars"] == get_settings().thanks_min_chars
    schema = (await client.get("/api/openapi.json")).json()
    response = schema["paths"]["/api/thanks/reasons"]["get"]["responses"]["200"]
    assert response["content"]["application/json"]["schema"]["$ref"].endswith("/ThanksReasonsOut")


async def test_manual_grant_reasons_from_settings(client, as_user, team):
    hr = await as_user("orlova.e")
    settings = get_settings()
    original = settings.manual_grant_reasons
    grant = {"employee_id": team["s1"], "amount": 15, "reason": "Особый вклад в пилот"}
    reasons = (await client.get("/api/hr/grains/reasons", headers=hr)).json()
    assert reasons == settings.manual_grant_reason_list and "Наставничество" in reasons
    settings.manual_grant_reasons = "Наставничество;Особый вклад в пилот"
    try:
        reasons = (await client.get("/api/hr/grains/reasons", headers=hr)).json()
        assert reasons == ["Наставничество", "Особый вклад в пилот"]
        granted = await client.post("/api/hr/grains/manual", json=grant, headers=hr)
        assert granted.status_code == 201, granted.text
    finally:
        settings.manual_grant_reasons = original
    assert (await client.post("/api/hr/grains/manual", json=grant, headers=hr)).status_code == 422


async def test_import_merch_keeps_orders_and_stock(client, tmp_path):
    async with session_factory()() as session:
        try:
            badge = await session.scalar(select(MerchItem).where(MerchItem.code == "badge"))
            stock, orders = badge.stock, await session.scalar(select(func.count()).select_from(MerchOrder))
            spec = [
                {"code": "badge", "name": badge.name, "price": badge.price + 5, "sizes": [], "stock": 999},
                {"code": "test_cap", "name": "Кепка", "price": 90, "sizes": ["M", "L"], "stock": 7},
            ]
            path = tmp_path / "merch.json"
            path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")

            items, report = await import_merch(session, path)
            assert report["created"] == 1 and report["updated"] >= 1
            assert items["badge"].price == spec[0]["price"] and items["badge"].stock == stock
            assert items["test_cap"].stock == 7 and items["test_cap"].sizes == ["M", "L"]
            await import_merch(session, path, set_stock=True)
            assert items["badge"].stock == 999
            assert await session.scalar(select(func.count()).select_from(MerchOrder)) == orders
            assert (await import_merch(session, get_settings().merch_catalog))[0]["badge"].price == 30
        finally:
            await session.rollback()
