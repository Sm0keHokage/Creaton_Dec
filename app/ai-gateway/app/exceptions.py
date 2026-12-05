from typing import List, Tuple
from app.schema import LLMProvider


class LLMGatewayError(Exception):
    """Базовое исключение сервиса"""
    pass


class GatewayError(LLMGatewayError):
    """Ошибка конкретного провайдера"""
    def __init__(self, message: str, provider: LLMProvider = None,
                 status_code: int = None):
        self.provider = provider
        self.status_code = status_code
        super().__init__(message)


class GatewayTimeoutError(GatewayError):
    """Таймаут провайдера"""
    pass


class GatewayRateLimitError(GatewayError):
    """Rate limit провайдера"""
    pass


class GatewayUnavailableError(GatewayError):
    """Не удалось подключиться к провайдеру"""
    pass


class AllGatewaysFailedError(LLMGatewayError):
    """Все провайдеры недоступны"""
    def __init__(self, errors: List[Tuple[LLMProvider, str]]):
        self.errors = errors
        details = "; ".join(
            f"{provider}: {error}" for provider, error in errors
        )
        super().__init__(f"All providers failed: {details}")


class ProviderNotConfiguredError(LLMGatewayError):
    """Провайдер не настроен"""
    pass


class PromptNotFoundError(LLMGatewayError):
    """Промпт не найден"""
    pass