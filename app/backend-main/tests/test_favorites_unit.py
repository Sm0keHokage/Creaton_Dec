"""Модульные тесты «Избранного»: снятые с публикации услуги и лимит. БД не нужна."""

from types import SimpleNamespace

from portal.services.favorites import FAVORITES_LIMIT, split_favorites


def fav(service_id):
    return SimpleNamespace(service_id=service_id)


def test_unpublished_service_is_hidden_and_not_counted():
    rows = [(fav(1), True), (fav(2), False), (fav(3), True)]
    visible, hidden = split_favorites(rows)
    assert [r.service_id for r in visible] == [1, 3]
    assert [r.service_id for r in hidden] == [2]


def test_republished_service_over_limit_stays_hidden():
    rows = [(fav(i), True) for i in range(1, FAVORITES_LIMIT + 2)]
    visible, hidden = split_favorites(rows)
    assert len(visible) == FAVORITES_LIMIT
    assert [r.service_id for r in hidden] == [FAVORITES_LIMIT + 1]


def test_hidden_keep_order():
    rows = [(fav(1), False), (fav(2), True), (fav(3), False)]
    visible, hidden = split_favorites(rows, limit=1)
    assert [r.service_id for r in visible] == [2]
    assert [r.service_id for r in hidden] == [1, 3]
