"""Модульные тесты признания и кофе-встреч: кварталы, правила, подбор пар. БД не нужна."""

import random
from datetime import date
from types import SimpleNamespace

from portal.config import get_settings
from portal.domain.coffee import Candidate
from portal.services.coffee import pair_up
from portal.services.recognition import (
    MANAGER_REASON,
    SAME_DEPARTMENT_MESSAGE,
    TEMPLATES,
    allowed_reasons,
    blocked_message,
    can_edit,
    compute_flags,
    department_roots,
    previous_quarter,
    quarter_of,
)
from portal.settings import Settings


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


# Оргструктура как в демо: Уралхим -> Финансовая дирекция -> МСФО и ОЦО; Коммерческая дирекция
TREE = {1: None, 2: 1, 3: 2, 4: 2, 5: 1}


def test_department_roots():
    assert department_roots(TREE, 1) == {1: 1, 2: 2, 3: 2, 4: 2, 5: 5}
    assert department_roots(TREE, 0) == {k: 1 for k in TREE}
    assert department_roots(TREE, 9) == {k: k for k in TREE}
    # Зацикленные parent_id из оргструктуры не вешают расчёт
    assert set(department_roots({7: 8, 8: 7}, 1)) == {7, 8}


def test_same_department_by_hierarchy():
    departments = department_roots(TREE, 1)
    ifrs, oco = emp(1, 3), emp(2, 4)
    assert blocked_message(ifrs, oco) is None
    assert blocked_message(ifrs, oco, departments) == SAME_DEPARTMENT_MESSAGE
    assert blocked_message(ifrs, emp(3, 5), departments) is None
    # Руководитель дирекции - не непосредственный руководитель сотрудника отдела
    director = emp(10, 2)
    assert blocked_message(director, emp(11, 4, manager=12), departments) == SAME_DEPARTMENT_MESSAGE
    assert blocked_message(director, emp(12, 4, manager=10), departments) is None
    assert blocked_message(emp(13, None), emp(14, None), departments) is None


class FakeSession:
    """Отдаёт результаты запросов compute_flags по порядку: взаимные, пара, повтор текста, за день."""

    def __init__(self, *values):
        self.values = list(values)

    async def scalar(self, statement):
        return self.values.pop(0)


UNIQUE_TEXT = "Коллега настроил стенд для нагрузочного теста и нашёл утечку памяти в сервисе отчётов за сутки"


async def flag_codes(mutual=0, pair=0, duplicate=None, daily=0, text=UNIQUE_TEXT) -> set[str]:
    thanks = SimpleNamespace(
        id=None, sender_id=1, recipient_id=2, quarter="2026-Q4", text=text, created_at=None
    )
    return {f["code"] for f in await compute_flags(FakeSession(mutual, pair, duplicate, daily), thanks)}


async def test_flag_thresholds():
    settings = get_settings()
    assert await flag_codes() == set()
    # «Больше 2 одному получателю за квартал»: отмечается третья, считаются уже существующие
    assert "pair_limit" not in await flag_codes(pair=settings.thanks_pair_limit - 1)
    assert "pair_limit" in await flag_codes(pair=settings.thanks_pair_limit)
    # «Больше 5 за день»: отмечается шестая
    assert "daily_limit" not in await flag_codes(daily=settings.thanks_daily_limit - 1)
    assert "daily_limit" in await flag_codes(daily=settings.thanks_daily_limit)
    assert await flag_codes(mutual=1) == {"mutual"}
    assert await flag_codes(duplicate=42) == {"duplicate_text"}
    assert await flag_codes(text=TEMPLATES[0] + " Спасибо!") == {"duplicate_text"}


def test_edit_after_clarification_only_before_release():
    def thanks(status, clarification=False):
        return SimpleNamespace(sender_id=1, status=status, clarification_requested=clarification)

    assert can_edit(thanks("returned"), 1) and not can_edit(thanks("returned"), 2)
    assert can_edit(thanks("approved", clarification=True), 1)
    assert not can_edit(thanks("approved"), 1)
    assert not can_edit(thanks("released", clarification=True), 1)
    assert not can_edit(thanks("pending"), 1)


def test_manual_grant_reasons_setting():
    settings = Settings(manual_grant_reasons=" Наставничество ;; Особый вклад в пилот;")
    assert settings.manual_grant_reason_list == ["Наставничество", "Особый вклад в пилот"]
    assert "Наставничество" in get_settings().manual_grant_reason_list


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
