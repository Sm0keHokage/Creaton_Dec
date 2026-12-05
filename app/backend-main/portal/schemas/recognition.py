from datetime import datetime

from pydantic import BaseModel, Field

from portal.schemas.common import ApiModel, Page


class EmployeeShort(ApiModel):
    id: int
    fio: str
    position: str | None = None
    department: str | None = None
    site: str | None = None
    business_unit: str


class ReasonOut(ApiModel):
    code: str
    label: str


class ThanksReasonsOut(ApiModel):
    reasons: list[ReasonOut]
    manager_reason: ReasonOut = Field(
        description="Единственное основание, когда отправитель - непосредственный руководитель (ФТ-31)"
    )
    min_chars: int = Field(description="Минимальная длина описания вклада")


class Flag(ApiModel):
    code: str
    label: str


class ThanksRecipientOut(ApiModel):
    employee: EmployeeShort
    ticket_id: int
    ticket_number: str | None = None
    ticket_title: str
    closed_at: datetime | None = None
    can_thank: bool
    blocked_message: str | None = None


class ThanksOut(ApiModel):
    id: int
    sender: EmployeeShort
    recipient: EmployeeShort
    reason: str
    reason_label: str
    text: str
    source: str
    ticket_id: int | None = None
    coffee_pair_id: int | None = None
    quarter: str
    status: str
    status_label: str
    hr_comment: str | None = Field(None, description="Комментарий HR при возврате или отклонении")
    contribution_missing: bool = False
    clarification_requested: bool = False
    can_edit: bool = False
    created_at: datetime
    released_at: datetime | None = None


class HrThanksOut(ThanksOut):
    flags: list[Flag]
    same_department: bool
    sender_is_manager: bool


class ThanksCheckIn(BaseModel):
    recipient_id: int | None = Field(
        None, description="Можно не указывать, если есть ticket_id или coffee_pair_id"
    )
    reason: str | None = None
    text: str = Field("", max_length=4000)
    ticket_id: int | None = Field(None, description="Из закрытой заявки: получатель - исполнитель")
    coffee_pair_id: int | None = Field(None, description="После кофе-встречи")


class ThanksCheckOut(ApiModel):
    ok: bool
    recipient: EmployeeShort | None = None
    allowed_reasons: list[ReasonOut]
    blocked_message: str | None = Field(None, description="Например, благодарность внутри департамента")
    errors: dict[str, str] = {}
    min_chars: int
    remaining_chars: int = Field(description="Сколько символов описания осталось до минимума")
    hint: str = "Что сделал коллега и какой результат получился"


class ThanksCreate(ThanksCheckIn):
    reason: str
    text: str = Field(..., max_length=4000)


class ThanksUpdate(BaseModel):
    reason: str | None = None
    text: str = Field(..., max_length=4000)


class HrDecision(BaseModel):
    comment: str | None = Field(None, max_length=2000)
    contribution_missing: bool = Field(False, description="Отметка «Вклад не описан» для руководителя")


class HrReasonedDecision(BaseModel):
    comment: str = Field(..., min_length=3, max_length=2000)


class LedgerOut(ApiModel):
    id: int
    amount: int
    kind: str
    reason: str
    comment: str | None = None
    author: str | None = None
    created_at: datetime


class GrainsOut(ApiModel):
    balance: int
    history: Page[LedgerOut]


class ManualGrantIn(BaseModel):
    employee_id: int
    amount: int = Field(..., ge=1)
    reason: str
    comment: str | None = Field(None, max_length=2000)


class ManualGrantOut(ApiModel):
    id: int
    employee: EmployeeShort
    amount: int
    reason: str
    comment: str | None
    author: str | None
    created_at: datetime


class QuarterCloseOut(ApiModel):
    quarter: str | None
    released: int
    credited: int
    recipients: int


class MerchItemOut(ApiModel):
    id: int
    code: str
    name: str
    description: str | None
    price: int
    sizes: list[str]
    stock: int
    in_stock: bool
    image_url: str | None
    affordable: bool


class MerchPage(Page[MerchItemOut]):
    balance: int
    sites: list[str]


class MerchOrderIn(BaseModel):
    item_id: int
    size: str | None = None
    site: str = Field(..., min_length=2, max_length=128)


class MerchOrderOut(ApiModel):
    id: int
    number: str
    item: MerchItemOut | None = None
    item_name: str
    size: str | None
    site: str
    price: int
    status: str
    status_label: str
    employee: EmployeeShort | None = None
    created_at: datetime
    updated_at: datetime


class MerchOrderCreated(ApiModel):
    order: MerchOrderOut
    balance: int
    message: str


class MerchStatusIn(BaseModel):
    status: str = Field(pattern="^(ready|issued|cancelled)$")


class LeaderStatusOut(ApiModel):
    kind: str
    period: str
    label: str


class TeamMemberStat(ApiModel):
    employee: EmployeeShort
    thanks: int
    counted: int = Field(description="Без отмеченных «Не учитывать при выборе лидеров»")
    leader: list[LeaderStatusOut]


class TeamThanksOut(ThanksOut):
    excluded_from_leaders: bool


class NominationOut(ApiModel):
    id: int
    quarter: str
    manager: EmployeeShort
    employee: EmployeeShort
    justification: str
    status: str
    approver: EmployeeShort
    comment: str | None
    created_at: datetime
    decided_at: datetime | None


class TeamDashboard(ApiModel):
    quarter: str
    department: str | None
    total: int
    members: list[TeamMemberStat]
    by_reason: dict[str, int]
    by_department: dict[str, int] = Field(description="Из каких подразделений пришли благодарности")
    items: list[TeamThanksOut]
    nominations: list[NominationOut]
    leaders_limit: int


class NominationIn(BaseModel):
    employee_id: int
    justification: str = Field(..., min_length=10, max_length=2000)


class NominationsIn(BaseModel):
    quarter: str | None = Field(None, pattern=r"^\d{4}-Q[1-4]$")
    nominations: list[NominationIn] = Field(..., min_length=1)


class ApprovalIn(BaseModel):
    decision: str = Field(pattern="^(approve|return)$")
    comment: str | None = Field(None, max_length=2000)


class YearCandidate(ApiModel):
    employee: EmployeeShort
    quarters: list[str]
    is_year_leader: bool


class YearLeadersIn(BaseModel):
    year: int = Field(..., ge=2020, le=2100)
    employee_ids: list[int] = Field(..., min_length=1)


class QuarterThanks(ApiModel):
    quarter: str
    count: int
    items: list[ThanksOut]


class ProfileCoffee(ApiModel):
    participant: bool
    new_acquaintances: int = Field(description="«Новых знакомств: N»")


class EmployeeProfile(ApiModel):
    employee: EmployeeShort
    is_me: bool
    thanks_by_quarter: list[QuarterThanks]
    leader: list[LeaderStatusOut]
    balance: int | None = Field(None, description="Только в своём профиле")
    coffee: ProfileCoffee | None = None
    can_thank: bool
    thank_blocked_message: str | None = None
