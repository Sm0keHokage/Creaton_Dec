"""Правила кофе-встреч без БД: площадка, сроки по частоте, ответы «Встреча состоялась?», время встречи."""

import random
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from portal.domain.coffee import Candidate
from portal.models import CoffeePair
from portal.schemas.coffee import ProposeTimeIn
from portal.services.coffee import (
    MET_ANSWER_DAYS,
    PAIR_LIFETIME_DAYS,
    can_answer,
    days_since,
    pair_expired,
    pair_up,
)

NOW = datetime(2026, 12, 5, 6, 0, tzinfo=UTC)


def make_pair(status: str = "proposed", created: datetime = NOW, **fields) -> CoffeePair:
    return CoffeePair(employee_a=1, employee_b=2, status=status, created_at=created, **fields)


def test_onsite_pair_only_on_one_site():
    perm = Candidate(1, 10, "onsite", False, "пермь")
    berezniki = Candidate(2, 20, "onsite", False, "березники")
    pairs, unmatched = pair_up([perm, berezniki], set(), random.Random(1))
    assert pairs == [] and len(unmatched) == 2

    colleague = Candidate(3, 30, "onsite", False, "пермь")
    for seed in range(10):
        pairs, unmatched = pair_up([perm, berezniki, colleague], set(), random.Random(seed))
        assert [{a.employee_id, b.employee_id} for a, b in pairs] == [{1, 3}]
        assert [c.employee_id for c in unmatched] == [2]

    unknown = [Candidate(4, 40, "onsite", False), Candidate(5, 50, "onsite", False)]
    assert pair_up(unknown, set(), random.Random(1))[0] == []
    online = [Candidate(6, 60, "online", False, "пермь"), Candidate(7, 70, "online", False, "березники")]
    assert len(pair_up(online, set(), random.Random(1))[0]) == 1


def test_frequency_counts_calendar_days():
    # Прошлый подбор был позже по времени суток, чем сегодняшний: срок «раз в 2 недели» всё равно подошёл
    created = datetime(2026, 11, 21, 6, 0, 0, 500, tzinfo=UTC)
    assert days_since(created, NOW) == 14
    assert days_since(created, NOW - timedelta(days=1)) == 13
    assert days_since(datetime(2026, 12, 5, 1, 0, tzinfo=timezone(timedelta(hours=5))), NOW) == 1


def test_pair_without_time_expires_at_end_of_period():
    later_in_day = NOW + timedelta(minutes=30)
    biweekly = make_pair(created=later_in_day - timedelta(days=14))
    assert pair_expired(biweekly, 14, NOW)
    assert not pair_expired(biweekly, 14, NOW - timedelta(days=1))
    assert not pair_expired(biweekly, 28, NOW)
    assert pair_expired(make_pair(created=later_in_day - timedelta(days=28)), 28, NOW)


def test_scheduled_pair_waits_for_meeting_and_answer():
    created = NOW - timedelta(days=14)
    upcoming = make_pair("scheduled", created, meeting_at=NOW + timedelta(days=2))
    assert not pair_expired(upcoming, 14, NOW)

    # Встреча назначена дальше предельного срока - пара всё равно закрывается
    far = make_pair("scheduled", created, meeting_at=NOW + timedelta(days=60))
    assert not pair_expired(far, 14, created + timedelta(days=PAIR_LIFETIME_DAYS - 1))
    assert pair_expired(far, 14, created + timedelta(days=PAIR_LIFETIME_DAYS))

    # После встречи есть время ответить, даже если период уже закончился
    recent = make_pair("scheduled", created, meeting_at=NOW - timedelta(days=1))
    deadline = recent.meeting_at + timedelta(days=MET_ANSWER_DAYS)
    assert not pair_expired(recent, 14, NOW)
    assert not pair_expired(recent, 14, deadline - timedelta(minutes=1))
    assert pair_expired(recent, 14, deadline)

    # Встреча прошла давно, но период не закончился - пара ещё открыта
    early = make_pair("scheduled", NOW - timedelta(days=5), meeting_at=NOW - timedelta(days=4))
    assert not pair_expired(early, 14, NOW)
    assert pair_expired(early, 14, NOW + timedelta(days=9))


def test_met_answers():
    passed = NOW - timedelta(hours=2)
    scheduled = make_pair("scheduled", NOW - timedelta(days=3), meeting_at=passed)
    assert can_answer(scheduled, 1, False, NOW) and can_answer(scheduled, 2, False, NOW)
    assert not can_answer(make_pair("scheduled", meeting_at=NOW + timedelta(hours=1)), 1, False, NOW)
    assert not can_answer(make_pair("proposed"), 1, False, NOW)

    # Первое «нет» закрыло пару: ответивший больше не отвечает, коллега - может, если нет жалобы
    closed = make_pair("skipped", meeting_at=passed, met_a=False)
    assert not can_answer(closed, 1, False, NOW)
    assert can_answer(closed, 2, False, NOW)
    assert not can_answer(closed, 2, True, NOW)
    assert can_answer(make_pair("done", meeting_at=passed, met_b=True), 1, False, NOW)

    # Пропущена через «Пропустить» или закрыта по сроку - ответов не было, переоткрыть нельзя
    assert not can_answer(make_pair("skipped", meeting_at=passed), 2, False, NOW)
    assert not can_answer(make_pair("expired", meeting_at=passed), 2, False, NOW)


def test_meeting_time_needs_timezone():
    with pytest.raises(ValidationError):
        ProposeTimeIn.model_validate({"meeting_at": "2030-01-15T09:00"})
    body = ProposeTimeIn.model_validate({"meeting_at": "2030-01-15T14:00+05:00"})
    assert body.meeting_at.astimezone(UTC) == datetime(2030, 1, 15, 9, tzinfo=UTC)
