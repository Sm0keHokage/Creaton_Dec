from portal.config import get_settings
from portal.integrations.gateway.client import GatewayClient

_gateway: GatewayClient | None = None


def get_gateway() -> GatewayClient | None:
    global _gateway
    settings = get_settings()
    if settings.rag_mode != "gateway" or not settings.ai_gateway_url:
        return None
    if _gateway is None:
        _gateway = GatewayClient(
            settings.ai_gateway_url, settings.ai_gateway_api_key, settings.ai_gateway_timeout_s
        )
    return _gateway
