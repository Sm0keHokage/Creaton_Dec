"""«Избранное»: снятые с публикации услуги и одновременные нажатия на звезду. Нужна PostgreSQL."""

import asyncio

import pytest

pytestmark = pytest.mark.usefixtures("database")


async def service_ids(client, admin):
    page = await client.get(
        "/api/admin/services", params={"limit": 100, "include_inactive": False}, headers=admin
    )
    return [s["id"] for s in page.json()["items"] if not s["external_url"]]


async def test_unpublished_favorite_does_not_block(client, as_user):
    admin = await as_user("sokolov.i")
    headers = await as_user("volkov.s")
    categories = (await client.get("/api/admin/categories", headers=admin)).json()
    body = {
        "code": "t_fav_hidden",
        "category_id": categories[0]["id"],
        "name": "Скоро снимут",
        "type": "new",
        "examples": ["скоро снимут услугу", "временная услуга", "услуга до конца недели"],
    }
    created = await client.post("/api/admin/services", json=body, headers=admin)
    assert created.status_code == 201, created.text
    hidden = created.json()["id"]
    ids = [i for i in await service_ids(client, admin) if i != hidden][:9]
    for service_id in [ids[0], hidden, *ids[1:7]]:
        assert (await client.put(f"/api/favorites/{service_id}", headers=headers)).status_code == 200

    assert (await client.delete(f"/api/admin/services/{hidden}", headers=admin)).status_code == 200
    visible = [s["id"] for s in (await client.get("/api/favorites", headers=headers)).json()]
    assert visible == ids[:7]

    order = list(reversed(visible))
    reordered = await client.put("/api/favorites/order", json={"service_ids": order}, headers=headers)
    assert reordered.status_code == 200, reordered.text
    assert [s["id"] for s in reordered.json()] == order
    assert (await client.put(f"/api/favorites/{ids[7]}", headers=headers)).status_code == 200
    assert (await client.put(f"/api/favorites/{ids[8]}", headers=headers)).status_code == 409

    # Услугу снова опубликовали: она не вытесняет добавленное позже и не ломает лимит
    republished = await client.patch(f"/api/admin/services/{hidden}", json={"is_active": True}, headers=admin)
    assert republished.status_code == 200, republished.text
    after = [s["id"] for s in (await client.get("/api/favorites", headers=headers)).json()]
    assert after == [*order, ids[7]]
    again = await client.put(
        "/api/favorites/order", json={"service_ids": list(reversed(after))}, headers=headers
    )
    assert again.status_code == 200, again.text
    removed = (await client.delete(f"/api/favorites/{ids[0]}", headers=headers)).json()
    assert hidden in [s["id"] for s in removed] and len(removed) == 8


async def test_star_double_click(client, as_user):
    admin = await as_user("sokolov.i")
    headers = await as_user("egorova.n")
    ids = (await service_ids(client, admin))[:9]
    url = f"/api/favorites/{ids[0]}"
    clicks = await asyncio.gather(*(client.put(url, headers=headers) for _ in range(3)))
    assert [r.status_code for r in clicks] == [200, 200, 200], [r.text for r in clicks]
    assert [s["id"] for s in (await client.get("/api/favorites", headers=headers)).json()] == [ids[0]]

    for service_id in ids[1:7]:
        assert (await client.put(f"/api/favorites/{service_id}", headers=headers)).status_code == 200
    last = await asyncio.gather(*(client.put(f"/api/favorites/{sid}", headers=headers) for sid in ids[7:9]))
    assert sorted(r.status_code for r in last) == [200, 409]
    assert len((await client.get("/api/favorites", headers=headers)).json()) == 8
