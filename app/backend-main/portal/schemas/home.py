from datetime import datetime

from pydantic import Field

from portal.schemas.catalog import CategoryOut, ServiceCard
from portal.schemas.common import ApiModel
from portal.schemas.tickets import TicketShort


class FrequentItemOut(ApiModel):
    service: ServiceCard
    count: int
    last_ticket_id: int | None = Field(None, description="Для «Повторить»")
    last_at: datetime | None = Field(None, description="Когда подавали последнюю заявку")


class FrequentOut(ApiModel):
    basis: str = Field(description="history | department | company")
    caption: str
    items: list[FrequentItemOut]


class BannerAction(ApiModel):
    label: str
    url: str | None = None
    kind: str = Field("link", description="link | add_favorite | onboarding")
    service_id: int | None = None


class Banner(ApiModel):
    key: str = Field(description="Ключ для скрытия через PATCH /me/settings hidden_cards")
    kind: str = Field(description="howto | waiting | topic")
    title: str
    text: str | None = None
    action: BannerAction | None = None
    ticket_id: int | None = None
    service_id: int | None = None


class NewsOut(ApiModel):
    id: int
    title: str
    body: str
    site: str | None
    url: str | None
    published_at: datetime


class OnboardingStep(ApiModel):
    target: str
    title: str
    text: str


class Onboarding(ApiModel):
    show: bool
    steps: list[OnboardingStep]


class SecondaryCard(ApiModel):
    """Карточка второстепенной колонки: признание, команда, кофе. По умолчанию свёрнута."""

    key: str
    kind: str = Field(description="recognition | team | coffee")
    title: str
    text: str | None = None
    count: int | None = Field(None, description="Число благодарностей за год или в команде")
    caption: str | None = Field(None, description="Подпись под числом: «в 2026 году»")
    collapsed: bool = True
    hideable: bool = False
    action: BannerAction | None = None


class Modules(ApiModel):
    recognition: bool
    coffee: bool


class HomeResponse(ApiModel):
    search_hint: str
    favorites: list[ServiceCard]
    frequent: FrequentOut
    tickets: list[TicketShort] = Field(description="Последние 3 заявки с этапом")
    categories: list[CategoryOut]
    banners: list[Banner]
    news: list[NewsOut]
    onboarding: Onboarding
    modules: Modules
    secondary: list[SecondaryCard] = Field([], description="Пусто, если модули признания и кофе выключены")
