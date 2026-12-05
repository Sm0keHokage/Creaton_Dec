"""Модульные тесты правил «Частых» (ФТ-21). БД не нужна."""

from types import SimpleNamespace

from portal.services.favorites import (
    FREQUENT_LIMIT,
    allowed_in_frequent,
    pick_history,
    pick_popular,
    popular_caption,
)


def svc(id_, is_finance=False, external_url=None, business_units=None):
    return SimpleNamespace(
        id=id_, is_finance=is_finance, external_url=external_url, business_units=business_units
    )


def catalog(*services):
    return {s.id: s for s in services}


def test_history_needs_two_tickets():
    services = catalog(svc(1), svc(2))
    assert pick_history({1: 1, 2: 2}, services, False, "UH") == [2]
    assert pick_history({1: 1}, services, False, "UH") == []


def test_history_order_and_limit():
    services = catalog(*(svc(i) for i in range(1, 8)))
    counts = {1: 2, 2: 5, 3: 3, 4: 3, 5: 2, 6: 4, 7: 2}
    assert pick_history(counts, services, False, "UH") == [2, 6, 3, 4, 1]
    assert len(pick_history(counts, services, False, "UH")) == FREQUENT_LIMIT


def test_history_skips_unpublished_before_limit():
    # Услуги 2 нет среди опубликованных: она не занимает место в пятёрке
    services = catalog(*(svc(i) for i in (1, 3, 4, 5, 6, 7)))
    counts = {1: 2, 2: 9, 3: 2, 4: 2, 5: 2, 6: 2, 7: 2}
    assert pick_history(counts, services, False, "UH") == [1, 3, 4, 5, 6]


def test_history_finance_only_for_finance_function():
    services = catalog(svc(1, is_finance=True), svc(2))
    counts = {1: 5, 2: 2}
    assert pick_history(counts, services, False, "UH") == [2]
    assert pick_history(counts, services, True, "UH") == [1, 2]


def test_history_skips_external_and_other_business_unit():
    services = catalog(svc(1, external_url="https://idm"), svc(2, business_units=["UH"]), svc(3))
    counts = {1: 3, 2: 3, 3: 2}
    assert pick_history(counts, services, False, "NBU") == [3]
    assert pick_history(counts, services, False, "UH") == [2, 3]


def test_allowed_in_frequent():
    assert allowed_in_frequent(svc(1), False, "UH")
    assert not allowed_in_frequent(svc(1, is_finance=True), False, "UH")
    assert allowed_in_frequent(svc(1, is_finance=True), True, "UH")
    assert not allowed_in_frequent(svc(1, external_url="https://water"), True, "UH")
    assert not allowed_in_frequent(svc(1, business_units=["UH"]), True, "NBU")


def test_popular_department_then_company():
    services = catalog(*(svc(i) for i in range(1, 9)))
    department = {1: 0.5, 2: 1.0}
    company = {2: 1.0, 3: 0.2, 4: 0.9, 5: 0.8, 6: 0.7, 7: 0.1}
    picked = pick_popular(department, company, services, False, "UH")
    assert [(s.id, from_department) for s, from_department in picked] == [
        (2, True),
        (1, True),
        (4, False),
        (5, False),
        (6, False),
    ]
    assert popular_caption(picked) == ("department", "Популярное в подразделении и компании")


def test_popular_without_department():
    services = catalog(*(svc(i) for i in range(1, 4)))
    picked = pick_popular({}, {1: 0.1, 2: 0.3, 3: 0.2}, services, False, "UH")
    assert [s.id for s, _ in picked] == [2, 3, 1]
    assert popular_caption(picked) == ("company", "Популярное в компании")


def test_popular_department_is_enough():
    services = catalog(*(svc(i) for i in range(1, 8)))
    department = {i: 1.0 - i / 10 for i in range(1, 7)}
    picked = pick_popular(department, {7: 1.0}, services, False, "UH")
    assert [s.id for s, _ in picked] == [1, 2, 3, 4, 5]
    assert popular_caption(picked) == ("department", "Популярное в вашем подразделении")


def test_popular_hides_finance_external_and_other_business_unit():
    services = catalog(
        svc(1, is_finance=True),
        svc(2, external_url="https://idm"),
        svc(3, business_units=["UH"]),
        svc(4),
        svc(5),
    )
    picked = pick_popular({1: 1.0, 2: 1.0}, {3: 1.0, 4: 0.5, 5: 0.4}, services, False, "NBU")
    assert [s.id for s, _ in picked] == [4, 5]
    assert popular_caption(picked) == ("company", "Популярное в компании")


def test_popular_finance_first_for_finance_function():
    services = catalog(svc(1), svc(2, is_finance=True), svc(3), svc(4, is_finance=True), svc(5))
    department = {1: 1.0, 2: 0.1}
    company = {3: 1.0, 4: 0.2, 5: 0.9}
    picked = pick_popular(department, company, services, True, "UH")
    # Финансовые - первыми, внутри групп подразделение раньше компании
    assert [s.id for s, _ in picked] == [2, 4, 1, 3, 5]
    plain = pick_popular(department, company, services, False, "UH")
    assert [s.id for s, _ in plain] == [1, 3, 5]
