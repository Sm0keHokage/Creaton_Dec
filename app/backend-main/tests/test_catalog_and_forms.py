"""Модульные тесты структуры каталога и форм. БД не нужна."""

from collections import Counter
from datetime import date
from types import SimpleNamespace

import pytest

from portal.config import get_settings
from portal.domain.user import CurrentUser
from portal.exceptions import FormError
from portal.seed.catalog_structure import CATEGORIES, CLARIFICATIONS, PROFILE_FIELDS, SERVICES
from portal.seed.importers import read_catalog_counts
from portal.services.forms import resolved_fields, validate_fields


def test_ten_categories():
    assert len(CATEGORIES) == 10


def test_each_service_once():
    codes = Counter(s["code"] for s in SERVICES)
    assert max(codes.values()) == 1
    names = Counter(s["name"] for s in SERVICES)
    assert max(names.values()) == 1


def test_legacy_theme_goes_to_one_service():
    legacy = Counter(name for s in SERVICES for name in s.get("legacy", []))
    assert [n for n, c in legacy.items() if c > 1] == []


def test_clarifications_point_to_services():
    codes = {s["code"] for s in SERVICES}
    assert all(o["service_code"] in codes for c in CLARIFICATIONS for o in c["options"])


def test_export_is_fully_mapped():
    """Каждая тема из выгрузки 2025 попадает в новую услугу, кроме тем без обращений."""
    counts = read_catalog_counts(get_settings().catalog_xlsx)
    legacy = {name for s in SERVICES for name in s.get("legacy", [])}
    assert sum(counts.values()) == 16392
    unmapped = {name: n for name, n in counts.items() if name not in legacy}
    assert unmapped == {}
    assert not legacy - set(counts)


def fake_user(**overrides) -> CurrentUser:
    employee = SimpleNamespace(
        id=1,
        fio="Петрова Марина Сергеевна",
        phone="+7",
        email=None,
        business_unit="UH",
        site="Пермь",
        position=None,
        hire_date=date(2020, 1, 1),
        department=SimpleNamespace(name="МСФО", is_finance_function=True),
    )
    for key, value in overrides.items():
        setattr(employee, key, value)
    return CurrentUser(employee=employee)  # type: ignore[arg-type]


NDFL = next(s for s in SERVICES if s["code"] == "hr_ndfl")
SCHEMA = {"fields": PROFILE_FIELDS + NDFL["form"]["fields"]}


def test_form_defaults_and_profile_fields():
    fields = {f["name"]: f for f in resolved_fields(SCHEMA, fake_user(), today=date(2026, 12, 5))}
    assert fields["year"]["default"] == 2025
    assert fields["copies"]["default"] == 1
    assert fields["fio"]["hidden"] and fields["fio"]["value"] == "Петрова Марина Сергеевна"


def test_validate_uses_defaults_and_profile():
    cleaned = validate_fields(SCHEMA, {"fio": "Чужое ФИО"}, fake_user(), today=date(2026, 12, 5))
    assert cleaned["year"] == 2025
    assert cleaned["fio"] == "Петрова Марина Сергеевна"
    assert cleaned["delivery"] == "В ОРК своей площадки"


def test_validate_errors():
    with pytest.raises(FormError) as exc:
        validate_fields(SCHEMA, {"year": "не число", "delivery": "Голубиная почта"}, fake_user())
    assert set(exc.value.errors) == {"year", "delivery"}


@pytest.mark.parametrize(
    ("submitted", "message"),
    [
        ({"copies": "nan"}, "Нужно число"),
        ({"copies": "inf"}, "Нужно число"),
        ({"copies": "1e400"}, "Нужно число"),
        ({"copies": "0"}, "Не меньше 1"),
        ({"copies": "-5"}, "Не меньше 1"),
        ({"copies": "1,5"}, "Нужно целое число"),
        ({"year": "1"}, "Не меньше 2000"),
        ({"year": "2027"}, "Не больше 2026"),
    ],
)
def test_number_bounds(submitted, message):
    with pytest.raises(FormError) as exc:
        validate_fields(SCHEMA, submitted, fake_user(), today=date(2026, 12, 5))
    assert exc.value.errors == {next(iter(submitted)): message}


def test_number_within_bounds():
    cleaned = validate_fields(SCHEMA, {"copies": "2", "year": "2026"}, fake_user(), today=date(2026, 12, 5))
    assert cleaned["copies"] == 2 and cleaned["year"] == 2026


def test_number_bounds_for_frontend():
    fields = {f["name"]: f for f in resolved_fields(SCHEMA, fake_user(), today=date(2026, 12, 5))}
    assert (fields["year"]["min"], fields["year"]["max"]) == (2000, 2026)
    assert fields["copies"]["min"] == 1 and fields["copies"]["integer"] is True


def test_newbie_rule():
    assert fake_user(hire_date=date.today()).is_newbie()
    assert not fake_user(hire_date=date(2020, 1, 1)).is_newbie()
