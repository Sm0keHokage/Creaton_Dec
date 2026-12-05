from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(ApiModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class ErrorResponse(BaseModel):
    """Ошибка API: 4xx, в том числе ошибки проверки полей (422), и 500."""

    detail: str = Field(description="Текст для пользователя")
    errors: dict[str, str] | None = Field(
        default=None, description="Ошибки по полям формы: имя поля (вложенные - через точку) - текст"
    )


class OkResponse(BaseModel):
    ok: bool = True
