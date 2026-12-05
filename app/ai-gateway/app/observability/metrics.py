import time
from collections import defaultdict
from typing import DefaultDict, Tuple

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request


class MetricsRegistry:
    def __init__(self) -> None:
        self.requests_total: DefaultDict[Tuple[str, str, int], int] = defaultdict(int)
        self.request_latency_sum: DefaultDict[Tuple[str, str], float] = defaultdict(float)
        self.request_latency_count: DefaultDict[Tuple[str, str], int] = defaultdict(int)
        self.provider_attempts_total: DefaultDict[Tuple[str, str], int] = defaultdict(int)
        self.failovers_total: DefaultDict[str, int] = defaultdict(int)
        self.rate_limit_hits_total: DefaultDict[str, int] = defaultdict(int)
        self.token_usage_total: DefaultDict[Tuple[str, str, str], int] = defaultdict(int)
        self.cost_usd_total: DefaultDict[Tuple[str, str], float] = defaultdict(float)

    def record(self, method: str, path: str, status_code: int, latency_seconds: float) -> None:
        normalized_path = self._normalize_path(path)
        self.requests_total[(method, normalized_path, status_code)] += 1
        self.request_latency_sum[(method, normalized_path)] += latency_seconds
        self.request_latency_count[(method, normalized_path)] += 1

    def render_prometheus(self) -> str:
        lines = [
            "# HELP ai_gateway_requests_total Total HTTP requests.",
            "# TYPE ai_gateway_requests_total counter",
        ]
        for (method, path, status), value in sorted(self.requests_total.items()):
            lines.append(
                f'ai_gateway_requests_total{{method="{method}",path="{path}",status="{status}"}} {value}'
            )

        lines.extend([
            "# HELP ai_gateway_request_latency_seconds_sum Total request latency seconds.",
            "# TYPE ai_gateway_request_latency_seconds_sum counter",
        ])
        for (method, path), value in sorted(self.request_latency_sum.items()):
            lines.append(
                f'ai_gateway_request_latency_seconds_sum{{method="{method}",path="{path}"}} {value:.6f}'
            )

        lines.extend([
            "# HELP ai_gateway_request_latency_seconds_count Request latency sample count.",
            "# TYPE ai_gateway_request_latency_seconds_count counter",
        ])
        for (method, path), value in sorted(self.request_latency_count.items()):
            lines.append(
                f'ai_gateway_request_latency_seconds_count{{method="{method}",path="{path}"}} {value}'
            )

        lines.extend([
            "# HELP ai_gateway_provider_attempts_total Provider attempts by status.",
            "# TYPE ai_gateway_provider_attempts_total counter",
        ])
        for (provider, status), value in sorted(self.provider_attempts_total.items()):
            lines.append(
                f'ai_gateway_provider_attempts_total{{provider="{provider}",status="{status}"}} {value}'
            )

        lines.extend([
            "# HELP ai_gateway_failovers_total Failovers from provider.",
            "# TYPE ai_gateway_failovers_total counter",
        ])
        for provider, value in sorted(self.failovers_total.items()):
            lines.append(
                f'ai_gateway_failovers_total{{provider="{provider}"}} {value}'
            )

        lines.extend([
            "# HELP ai_gateway_rate_limit_hits_total Rate limit hits by scope.",
            "# TYPE ai_gateway_rate_limit_hits_total counter",
        ])
        for scope, value in sorted(self.rate_limit_hits_total.items()):
            lines.append(
                f'ai_gateway_rate_limit_hits_total{{scope="{scope}"}} {value}'
            )

        lines.extend([
            "# HELP ai_gateway_token_usage_total Token usage by provider/model/type.",
            "# TYPE ai_gateway_token_usage_total counter",
        ])
        for (provider, model, token_type), value in sorted(self.token_usage_total.items()):
            lines.append(
                f'ai_gateway_token_usage_total{{provider="{provider}",model="{model}",type="{token_type}"}} {value}'
            )

        lines.extend([
            "# HELP ai_gateway_cost_usd_total Estimated cost in USD.",
            "# TYPE ai_gateway_cost_usd_total counter",
        ])
        for (provider, model), value in sorted(self.cost_usd_total.items()):
            lines.append(
                f'ai_gateway_cost_usd_total{{provider="{provider}",model="{model}"}} {value:.8f}'
            )

        return "\n".join(lines) + "\n"

    def record_provider_attempt(self, provider: str, status: str) -> None:
        self.provider_attempts_total[(provider, status)] += 1

    def record_failover(self, provider: str) -> None:
        self.failovers_total[provider] += 1

    def record_rate_limit_hit(self, scope: str) -> None:
        self.rate_limit_hits_total[scope] += 1

    def record_tokens(
        self,
        *,
        provider: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
    ) -> None:
        self.token_usage_total[(provider, model, "prompt")] += prompt_tokens
        self.token_usage_total[(provider, model, "completion")] += completion_tokens
        self.token_usage_total[(provider, model, "total")] += prompt_tokens + completion_tokens

    def record_cost(self, *, provider: str, model: str, cost_usd: float) -> None:
        self.cost_usd_total[(provider, model)] += cost_usd

    def reset(self) -> None:
        self.requests_total.clear()
        self.request_latency_sum.clear()
        self.request_latency_count.clear()
        self.provider_attempts_total.clear()
        self.failovers_total.clear()
        self.rate_limit_hits_total.clear()
        self.token_usage_total.clear()
        self.cost_usd_total.clear()

    @staticmethod
    def _normalize_path(path: str) -> str:
        if path.startswith("/api/prompts/"):
            return "/api/prompts/{prompt_id}"
        if path.startswith("/admin/prompts/"):
            return "/admin/prompts/{prompt_id}"
        return path


metrics_registry = MetricsRegistry()


class MetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start = time.monotonic()
        response = await call_next(request)
        latency = time.monotonic() - start
        metrics_registry.record(
            request.method,
            request.url.path,
            response.status_code,
            latency,
        )
        return response
