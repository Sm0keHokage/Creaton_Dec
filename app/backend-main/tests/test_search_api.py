"""Поиск через API: запрос без слов, выбор услуги, повтор той же выдачи, словоформы уточнений,
синонимы словаря в выгрузке для rag-service. Нужна PostgreSQL."""

import pytest

pytestmark = pytest.mark.usefixtures("database")


async def test_query_without_words_is_rejected(client, as_user):
    headers = await as_user("egorova.n")
    admin = await as_user("sokolov.i")
    before = (await client.get("/api/reports/pilot", headers=admin)).json()
    for q in ("   ", "???"):
        response = await client.get("/api/search", params={"q": q}, headers=headers)
        assert response.status_code == 422, q
    after = (await client.get("/api/reports/pilot", headers=admin)).json()
    assert after["searches"] == before["searches"]
    report = (await client.get("/api/reports/empty-searches", headers=admin)).json()
    assert not [r for r in report if r["query"] == ""]


async def test_click_unknown_service(client, as_user):
    headers = await as_user("egorova.n")
    found = (await client.get("/api/search", params={"q": "справка 2ндфл"}, headers=headers)).json()
    ndfl = found["results"][0]["service"]
    bad = await client.post(
        f"/api/search/{found['search_id']}/click", json={"service_id": 10**9}, headers=headers
    )
    assert bad.status_code == 404
    assert bad.json()["detail"] == "Услуга не найдена"
    ok = await client.post(
        f"/api/search/{found['search_id']}/click", json={"service_id": ndfl["id"]}, headers=headers
    )
    assert ok.status_code == 200
    missing = await client.post(
        "/api/search/999999999/click", json={"service_id": ndfl["id"]}, headers=headers
    )
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Поиск не найден"


async def test_sort_switch_is_the_same_search(client, as_user):
    """«По релевантности» / «Популярные» и обновление выдачи - один поиск в search_log."""
    headers = await as_user("egorova.n")
    admin = await as_user("sokolov.i")
    before = (await client.get("/api/reports/pilot", headers=admin)).json()
    params = {"q": "доступ к папке бухгалтерии"}
    first = (await client.get("/api/search", params=params, headers=headers)).json()
    popular = (await client.get("/api/search", params={**params, "sort": "popular"}, headers=headers)).json()
    again = (await client.get("/api/search", params=params, headers=headers)).json()
    assert first["search_id"] == popular["search_id"] == again["search_id"]
    assert popular["sort"] == "popular"
    after = (await client.get("/api/reports/pilot", headers=admin)).json()
    assert after["searches"] == before["searches"] + 1

    # Другой сотрудник с той же ссылкой - отдельный поиск
    other = (await client.get("/api/search", params=params, headers=await as_user("pavlov.r"))).json()
    assert other["search_id"] != first["search_id"]

    # После заявки по этому поиску тот же запрос - уже новый поиск
    created = await client.post(
        "/api/tickets/free-form",
        json={"text": "Нужен доступ к папке бухгалтерии", "search_id": first["search_id"]},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    repeated = (await client.get("/api/search", params=params, headers=headers)).json()
    assert repeated["search_id"] != first["search_id"]


async def test_clarification_for_other_word_form(client, as_user):
    headers = await as_user("egorova.n")
    found = (await client.get("/api/search", params={"q": "машину"}, headers=headers)).json()
    assert [c["label"] for c in found["clarifications"]] == ["Автомобиль", "Виртуальная машина"]
    assert found["clarification_term"] == "машина"

    vm = (await client.get("/api/search", params={"q": "виртуальная машина"}, headers=headers)).json()
    assert vm["clarifications"] == []
    assert vm["results"][0]["service"]["code"] == "tech_vm"


async def test_rag_export_has_dictionary_synonyms(client, as_user):
    key = {"X-Internal-Key": "test-internal"}
    first_line = await as_user("ivanov.p")
    export = (await client.get("/api/internal/rag/export", headers=key)).json()
    printer = next(c for c in export["cards"] if c["code"] == "broken_printer")
    assert "принтер полосит" not in printer["synonyms"]
    created = await client.post(
        "/api/admin/synonyms",
        json={"term": "Принтер полосит", "service_id": printer["service_id"]},
        headers=first_line,
    )
    assert created.status_code == 201, created.text
    try:
        export = (await client.get("/api/internal/rag/export", headers=key)).json()
        printer = next(c for c in export["cards"] if c["code"] == "broken_printer")
        assert "принтер полосит" in printer["synonyms"]
        assert len(printer["synonyms"]) == len(set(printer["synonyms"]))
    finally:
        await client.delete(f"/api/admin/synonyms/{created.json()['id']}", headers=first_line)
