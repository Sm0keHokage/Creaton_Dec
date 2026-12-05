"""Модульные тесты признания и кофе-встреч: кварталы, правила, подбор пар. БД не нужна."""

import random
from datetime import date
from types import SimpleNamespace

from portal.domain.coffee import Candidate
from portal.services.coffee import pair_up
from portal.services.recognition import (
    MANAGER_REASON,
    SAME_DEPARTMENT_MESSAGE,
    allowed_reasons,
    blocked_message,
    previous_quarter,
    quarter_of,
)


def test_quarters():
    assert quarter_of(date(2026, 12, 5)) == "2026-Q4"
    assert quarter_of(date(2026, 1, 1)) == "2026-Q1"
    assert previous_quarter("2026-Q1") == "2025-Q4"
    assert previous_quarter("2026-Q3") == "2026-Q2"


def emp(id_, dept, manager=None):
    return SimpleNamespace(id=id_, department_id=dept, manager_id=manager)


def test_same_department_blocked_unless_manager():
    sender, colleague = emp(1, 10), emp(2, 10)
    assert blocked_message(sender, colleague) == SAME_DEPARTMENT_MESSAGE
    subordinate = emp(3, 10, manager=1)
    assert blocked_message(sender, subordinate) is None
    assert [r.code for r in allowed_reasons(sender, subordinate)] == [MANAGER_REASON[0]]
    other = emp(4, 20)
    assert blocked_message(sender, other) is None
    assert len(allowed_reasons(sender, other)) == 6
    assert blocked_message(sender, sender) == "Нельзя поблагодарить себя"


def test_pair_up_rules():
    candidates = [
        Candidate(1, 10, "online", False),
        Candidate(2, 10, "online", False),
        Candidate(3, 20, "online", False),
        Candidate(4, 30, "onsite", False),
    ]
    pairs, unmatched = pair_up(candidates, set(), random.Random(1))
    assert len(pairs) == 1
    a, b = pairs[0]
    assert a.department_id != b.department_id and a.format == b.format == "online"
    assert {c.employee_id for c in unmatched} >= {4}


def test_pair_up_no_repeats_and_priority_first():
    candidates = [Candidate(1, 10, "online", False), Candidate(2, 20, "online", False)]
    pairs, unmatched = pair_up(candidates, {frozenset((1, 2))}, random.Random(1))
    assert pairs == [] and len(unmatched) == 2

    waiting = Candidate(5, 50, "online", True)
    many = [Candidate(i, i * 10, "online", False) for i in range(6, 12)] + [waiting]
    for seed in range(20):
        pairs, _ = pair_up(many, set(), random.Random(seed))
        assert any(waiting in p for p in pairs)
