"""Админка каталога и синонимов, доступность услуг по бизнес-единице. Нужна PostgreSQL."""

import pytest

pytestmark = pytest.mark.usefixtures("database")

PROFILE_NAMES = ["fio", "phone", "department", "business_unit"]


# ИИ-21: опубликовать можно только услугу с 3 примерами формулировок
EXAMPLES = ["тестовый образец альфа", "тестовый образец бета", "тестовый образец гамма"]


async def new_service(client, admin, code, **extra):
    categories = (await client.get("/api/admin/categories", headers=admin)).json()
    body = {
        "code": code,
        "category_id": categories[0]["id"],
        "name": f"Тестовая услуга {code}",
        "type": "new",
        "examples": EXAMPLES,
        "form_schema": {"fields": [{"name": "what", "label": "Что нужно", "type": "text", "required": True}]},
        **extra,
    }
    response = await client.post("/api/admin/services", json=body, headers=admin)
    assert response.status_code == 201, response.text
    return response.json()


async def test_admin_form_schema_checked(client, as_user):
    admin = await as_user("sokolov.i")
    categories = (await client.get("/api/admin/categories", headers=admin)).json()
    base = {
        "code": "t_form_bad",
        "category_id": categories[0]["id"],
        "name": "Плохая форма",
        "type": "new",
        "examples": EXAMPLES,
    }
    for field, message in [
        ({"name": "x", "type": "text"}, "label"),
        ({"name": "x", "label": "X", "type": "select"}, "options"),
        ({"name": "fio", "label": "ФИО", "type": "text"}, "source=profile"),
        # строка в границах числа давала 500 при подаче заявки: сравнение str и float
        ({"name": "qty", "label": "Количество", "type": "number", "default": 1, "min": "1"}, "min"),
        ({"name": "qty", "label": "Количество", "type": "number", "default": "1"}, "по умолчанию"),
        ({"name": "qty", "label": "Количество", "type": "number", "min": 5, "max": 2}, "min больше max"),
        ({"name": "when", "label": "Когда", "type": "date", "min": 1}, "только у числового"),
        ({"name": "x", "label": "X", "type": "text", "required": "false"}, "required"),
    ]:
        bad = await client.post(
            "/api/admin/services", json={**base, "form_schema": {"fields": [field]}}, headers=admin
        )
        assert bad.status_code == 422, bad.text
        assert message in bad.json()["detail"]

    created = await new_service(client, admin, "t_form_ok")
    assert [f["name"] for f in created["form_schema"]["fields"]] == [*PROFILE_NAMES, "what"]
    employee = await as_user("lebedeva.k")
    detail = await client.get(f"/api/services/{created['id']}", headers=employee)
    assert detail.status_code == 200, detail.text
    hidden = {f["name"]: f["value"] for f in detail.json()["form"] if f["hidden"]}
    assert hidden["fio"] == "Лебедева Ксения Андреевна" and set(hidden) == set(PROFILE_NAMES)

    url = f"/api/admin/services/{created['id']}"
    assert (await client.patch(url, json={"form_schema": None}, headers=admin)).status_code == 422
    assert (
        await client.patch(url, json={"form_schema": {"fields": [{"name": "x"}]}}, headers=admin)
    ).status_code == 422


async def test_admin_external_service_form(client, as_user):
    admin = await as_user("sokolov.i")
    external = await new_service(
        client, admin, "t_external", form_schema={"fields": []}, external_url="https://idm.example.local"
    )
    assert external["form_schema"] == {"fields": []}
    patched = await client.patch(
        f"/api/admin/services/{external['id']}", json={"external_url": None}, headers=admin
    )
    assert patched.status_code == 200, patched.text
    assert [f["name"] for f in patched.json()["form_schema"]["fields"]] == PROFILE_NAMES


async def test_admin_patch_rejects_nulls(client, as_user):
    admin = await as_user("sokolov.i")
    service = await new_service(client, admin, "t_nulls", description="Описание")
    url = f"/api/admin/services/{service['id']}"
    for body in ({"name": None}, {"sla_days": None}, {"synonyms": None}, {"is_active": None}):
        response = await client.patch(url, json=body, headers=admin)
        assert response.status_code == 422, (body, response.text)
    cleared = await client.patch(url, json={"description": None, "business_units": None}, headers=admin)
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["description"] is None

    category = (await client.get("/api/admin/categories", headers=admin)).json()[0]
    for body in ({"sort_order": None}, {"name": None}):
        response = await client.patch(f"/api/admin/categories/{category['id']}", json=body, headers=admin)
        assert response.status_code == 422, response.text


async def test_admin_business_units_and_names(client, as_user):
    admin = await as_user("sokolov.i")
    categories = (await client.get("/api/admin/categories", headers=admin)).json()
    typo = await client.post(
        "/api/admin/services",
        json={
            "code": "t_bu_typo",
            "category_id": categories[0]["id"],
            "name": "Услуга с опечаткой в БЕ",
            "type": "new",
            "examples": EXAMPLES,
            "business_units": ["uh"],
        },
        headers=admin,
    )
    assert typo.status_code == 422 and "uh" in typo.json()["detail"]

    service = await new_service(client, admin, "t_bu_ok", business_units=["UH"])
    assert service["business_units"] == ["UH"]
    url = f"/api/admin/services/{service['id']}"
    emptied = await client.patch(url, json={"business_units": []}, headers=admin)
    assert emptied.json()["business_units"] is None
    assert (await client.patch(url, json={"business_units": ["XX"]}, headers=admin)).status_code == 422

    duplicate = await client.post(
        "/api/admin/services",
        json={
            "code": "t_name_dup",
            "category_id": categories[0]["id"],
            "name": "проблема с принтером",
            "type": "broken",
            "examples": EXAMPLES,
        },
        headers=admin,
    )
    assert duplicate.status_code == 409, duplicate.text
    renamed = await client.patch(url, json={"name": "Проблема с принтером"}, headers=admin)
    assert renamed.status_code == 409


async def test_synonym_patch_duplicate(client, as_user):
    admin = await as_user("sokolov.i")
    first_line = await as_user("ivanov.p")
    service = await new_service(client, admin, "t_syn", synonyms=["стартовый термин"])
    ids = []
    for term in ("первый термин", "второй термин"):
        created = await client.post(
            "/api/admin/synonyms", json={"term": term, "service_id": service["id"]}, headers=first_line
        )
        assert created.status_code == 201, created.text
        ids.append(created.json()["id"])
    url = f"/api/admin/synonyms/{ids[1]}"
    assert (await client.patch(url, json={"term": "Первый термин"}, headers=first_line)).status_code == 409
    assert (await client.patch(url, json={"term": "!!!"}, headers=first_line)).status_code == 422
    assert (await client.patch(url, json={"term": None}, headers=first_line)).status_code == 422
    ok = await client.patch(url, json={"term": "Третий термин"}, headers=first_line)
    assert ok.status_code == 200 and ok.json()["term"] == "третий термин"

    in_card = {"term": "Стартовый термин", "service_id": service["id"]}
    assert (await client.post("/api/admin/synonyms", json=in_card, headers=first_line)).status_code == 409


async def test_first_line_sees_and_edits_card_synonyms(client, as_user):
    admin = await as_user("sokolov.i")
    first_line = await as_user("ivanov.p")
    everything = (await client.get("/api/admin/synonyms", headers=first_line)).json()
    vpn = [s for s in everything if s["term"] == "впн"]
    assert vpn and vpn[0]["source"] == "card" and vpn[0]["id"] is None
    assert any(s["source"] == "dictionary" and s["needs_clarification"] for s in everything)

    service = await new_service(client, admin, "t_card_syn", synonyms=["ошибочный синоним"])
    url = f"/api/admin/services/{service['id']}/synonyms"
    listed = (
        await client.get("/api/admin/synonyms", params={"service_id": service["id"]}, headers=first_line)
    ).json()
    assert [(s["term"], s["source"]) for s in listed] == [("ошибочный синоним", "card")]

    employee = await as_user("kuznetsov.d")
    found = (await client.get("/api/search", params={"q": "ошибочный синоним"}, headers=employee)).json()
    assert found["results"][0]["service"]["id"] == service["id"]

    replaced = await client.put(
        url, json={"synonyms": ["Квантовая флюктуация", "квантовая флюктуация", " "]}, headers=first_line
    )
    assert replaced.status_code == 200, replaced.text
    assert [s["term"] for s in replaced.json()] == ["квантовая флюктуация"]
    found = (await client.get("/api/search", params={"q": "квантовая флюктуация"}, headers=employee)).json()
    assert found["results"][0]["service"]["id"] == service["id"]
    gone = (await client.get("/api/search", params={"q": "ошибочный синоним"}, headers=employee)).json()
    assert service["id"] not in [r["service"]["id"] for r in gone["results"]]

    assert (await client.put(url, json={"synonyms": []}, headers=employee)).status_code == 403


async def test_service_published_only_with_three_examples(client, as_user):
    """ИИ-21: без 3 разных примеров формулировок услугу нельзя создать опубликованной или опубликовать."""
    admin = await as_user("sokolov.i")
    categories = (await client.get("/api/admin/categories", headers=admin)).json()
    body = {
        "code": "t_few_examples",
        "category_id": categories[0]["id"],
        "name": "Услуга без примеров",
        "type": "new",
        "examples": ["пример", "Пример ", "другой пример"],
    }
    rejected = await client.post("/api/admin/services", json=body, headers=admin)
    assert rejected.status_code == 422 and "примеров" in rejected.json()["detail"]

    draft = await client.post("/api/admin/services", json={**body, "is_active": False}, headers=admin)
    assert draft.status_code == 201, draft.text
    url = f"/api/admin/services/{draft.json()['id']}"
    assert (await client.patch(url, json={"is_active": True}, headers=admin)).status_code == 422
    published = await client.patch(url, json={"is_active": True, "examples": EXAMPLES}, headers=admin)
    assert published.status_code == 200 and published.json()["is_active"] is True
    assert (await client.patch(url, json={"examples": EXAMPLES[:2]}, headers=admin)).status_code == 422


async def test_unavailable_for_other_business_unit(client, as_user):
    """Услуги чужой бизнес-единицы видны в каталоге, но помечены как недоступные (ФТ-18)."""
    headers = await as_user("belova.o")
    categories = (await client.get("/api/categories", headers=headers)).json()
    finance = next(c for c in categories if c["code"] == "finance")
    items = (await client.get(f"/api/categories/{finance['id']}/services", headers=headers)).json()["items"]
    robots = next(s for s in items if s["code"] == "fin_robots_uuo")
    assert robots["available"] is False and robots["business_units"] == ["UH"]
    assert any(s["available"] for s in items)

    detail = (await client.get(f"/api/services/{robots['id']}", headers=headers)).json()
    assert detail["available"] is False and "Уралхим" in detail["unavailable_reason"]
    own = (await client.get(f"/api/services/{robots['id']}", headers=await as_user("petrova.m"))).json()
    assert own["available"] is True and own["unavailable_reason"] is None

    frequent = (await client.get("/api/frequent", headers=headers)).json()
    assert len(frequent["items"]) == 5
    assert all(i["service"]["available"] for i in frequent["items"])
