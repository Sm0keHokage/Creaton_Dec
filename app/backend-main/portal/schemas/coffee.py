from datetime import date, datetime

from pydantic import AwareDatetime, BaseModel, Field

from portal.schemas.common import ApiModel
from portal.schemas.recognition import EmployeeShort


class CoffeeProfileOut(ApiModel):
    enabled: bool
    frequency: str
    format: str
    interests: list[str]
    paused_until: date | None
    visibility: str
    channel: str
    new_acquaintances: int


class CoffeeProfileIn(BaseModel):
    enabled: bool
    frequency: str = Field("monthly", pattern="^(biweekly|monthly)$")
    format: str = Field("online", pattern="^(onsite|online)$")
    interests: list[str] = Field([], max_length=20)
    paused_until: date | None = None
    visibility: str = Field("all", pattern="^(all|nobody)$")
    channel: str = Field("portal", pattern="^(portal|email)$")


class CoffeePartner(EmployeeShort):
    interests: list[str] = []


class CoffeePairOut(ApiModel):
    id: int
    period: str
    status: str
    status_label: str
    format: str
    partner: CoffeePartner
    meeting_at: datetime | None
    proposed_by_me: bool
    can_message: bool
    ask_met: bool = Field(description="После даты встречи - вопрос «Встреча состоялась?»")
    my_answer: bool | None
    can_thank: bool = Field(description="Кнопка «Поблагодарить коллегу» после встречи")
    messages: int


class CoffeeCurrent(ApiModel):
    enabled: bool
    paused: bool
    pair: CoffeePairOut | None
    new_acquaintances: int
    hint: str


class ProposeTimeIn(BaseModel):
    # Без часового пояса время неоднозначно для участников из разных городов: такое значение - 422
    meeting_at: AwareDatetime = Field(
        description="Время с часовым поясом (ISO 8601), например 2026-12-10T12:00:00+05:00"
    )


class MetIn(BaseModel):
    met: bool


class ComplaintIn(BaseModel):
    text: str = Field(..., min_length=3, max_length=2000)


class CoffeeMessageIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)


class CoffeeMessageOut(ApiModel):
    id: int
    sender_id: int
    mine: bool
    text: str
    created_at: datetime


class MatchOut(ApiModel):
    pairs: int
    unmatched: int
    expired: int


class ComplaintOut(BaseModel):
    id: int
    pair_id: int
    author_id: int
    text: str
    created_at: datetime
