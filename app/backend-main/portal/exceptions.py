"""Исключения бизнес-логики и интеграций. Эндпоинты превращают их в HTTP-ответы."""


class TicketError(Exception):
    def __init__(self, status_code: int, detail: str, errors: dict[str, str] | None = None):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.errors = errors


class RecognitionError(Exception):
    def __init__(self, status_code: int, detail: str, errors: dict[str, str] | None = None):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.errors = errors


class FavoriteError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class FormError(Exception):
    def __init__(self, errors: dict[str, str]):
        super().__init__("Проверьте поля формы")
        self.errors = errors


class PushGone(Exception):
    """Подписка больше не действует (404/410): её нужно удалить."""


class GatewayError(Exception):
    """ai-gateway недоступен или вернул ответ, который нельзя использовать."""


class GatewayAnswerError(GatewayError):
    """Ответ модели не прошёл проверку (ИИ-19): не JSON, услуга не из кандидатов, поле не из формы."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems
