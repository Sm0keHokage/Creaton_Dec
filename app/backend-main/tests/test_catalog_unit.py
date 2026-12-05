"""Модульные тесты проверки form_schema в админке и карточки услуги. БД не нужна."""

from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from portal.domain.user import PROFILE_KEYS, CurrentUser
from portal.routers.admin import _checked_form
from portal.schemas.admin import FormFieldIn
from portal.seed.catalog_structure import PROFILE_FIELDS, SERVICES
from portal.services.catalog import form_fields, to_card, unavailable_reason


def make_user(business_unit="UH"):
    employee = SimpleNamespace(
        id=1,
        fio="Иванов Иван",
        phone="+7",
        email="i@example.local",
        department=None,
        business_unit=business_unit,
        site="Пермь",
        position="Инженер",
        hire_date=date(2020, 1, 1),
    )
    return CurrentUser(employee=employee)


def make_service(**extra):
    data = {
        "id": 1,
        "code": "test",
        "name": "Тест",
        "category": SimpleNamespace(id=1, code="tech", name="Техника"),
        "type": "new",
        "sla_days": 3,
        "is_finance": False,
        "external_url": None,
        "business_units": None,
        "form_schema": {"fields": []},
    }
    return SimpleNamespace(**{**data, **extra})


def test_seed_forms_pass_admin_check():
    """Схему, полученную из GET /admin/services, можно отправить обратно без правок."""
    for item in SERVICES:
        for field in PROFILE_FIELDS + item.get("form", {}).get("fields", []):
            FormFieldIn.model_validate(field)


def test_profile_keys_match_profile_values():
    assert set(make_user().profile_values()) == PROFILE_KEYS


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ({"name": "x", "type": "text"}, "label"),
        ({"name": "x", "label": "X", "type": "select"}, "options"),
        ({"name": "x", "label": "X", "type": "select", "options": ["a"], "default": "b"}, "options"),
        ({"name": "x", "label": "X", "type": "select", "options": [1, 2]}, "options"),
        ({"name": "x", "label": "X", "type": "color"}, "type"),
        ({"name": "Bad name", "label": "X", "type": "text"}, "name"),
        ({"name": "fio", "label": "ФИО", "type": "text"}, "source=profile"),
        ({"name": "boss", "label": "Руководитель", "type": "text", "source": "profile"}, "boss"),
    ],
)
def test_bad_form_field(field, message):
    with pytest.raises(HTTPException) as exc:
        _checked_form({"fields": [field]}, None)
    assert exc.value.status_code == 422
    assert message in exc.value.detail
    assert exc.value.detail.startswith("Поле формы №1")


def test_form_gets_profile_fields():
    own = {"name": "what", "label": "Что случилось", "type": "textarea"}
    schema = _checked_form({"fields": [own]}, None)
    assert [f["name"] for f in schema["fields"]] == ["fio", "phone", "department", "business_unit", "what"]
    assert all(f["source"] == "profile" for f in schema["fields"][:4])

    custom_phone = {**PROFILE_FIELDS[1], "label": "Рабочий телефон"}
    schema = _checked_form({"fields": [custom_phone, own]}, None)
    assert [f["name"] for f in schema["fields"]] == ["fio", "department", "business_unit", "phone", "what"]

    assert _checked_form({"fields": []}, "https://idm.example.local") == {"fields": []}


def test_form_rejects_duplicates_and_bad_shape():
    field = {"name": "what", "label": "Что", "type": "text"}
    with pytest.raises(HTTPException):
        _checked_form({"fields": [field, field]}, None)
    for schema in (None, {}, {"fields": "what"}):
        with pytest.raises(HTTPException) as exc:
            _checked_form(schema, None)
        assert exc.value.status_code == 422


def test_card_available_by_business_unit():
    service = make_service(business_units=["UH"])
    assert to_card(service, {}, set(), business_unit="UH").available is True
    card = to_card(service, {}, set(), business_unit="NBU")
    assert card.available is False and card.business_units == ["UH"]
    assert to_card(make_service(), {}, set(), business_unit="NBU").available is True
    assert "Уралхим" in unavailable_reason(service)


def test_broken_saved_field_does_not_break_card():
    service = make_service(
        form_schema={
            "fields": [
                {"name": "no_label", "type": "text"},
                {"name": "what", "label": "Что", "type": "text"},
                PROFILE_FIELDS[0],
            ]
        }
    )
    fields = form_fields(service, make_user())
    assert [f.name for f in fields] == ["what", "fio"]
    assert fields[1].value == "Иванов Иван" and fields[1].hidden


def test_every_card_has_three_examples():
    """ИИ-21: у каждой услуги каталога не меньше 3 разных примеров формулировок, а у модели - не больше 5."""
    for s in SERVICES:
        examples = {e.strip().casefold() for e in s["examples"]}
        assert 3 <= len(examples) <= 5, s["code"]


def test_form_prefill_from_history():
    """РК-2: «Система» из прошлой заявки - значение по умолчанию поля, остальные поля не трогаются."""
    service = SimpleNamespace(
        code="access_is", form_schema=next(s for s in SERVICES if s["code"] == "access_is")["form"]
    )
    fields = {f.name: f for f in form_fields(service, make_user(), {"system": "1С:ЗУП", "other": "x"})}
    assert fields["system"].default == "1С:ЗУП"
    assert fields["period"].default == "Постоянно" and fields["role"].default is None
