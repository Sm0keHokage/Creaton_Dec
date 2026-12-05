from prometheus_client import Counter, Histogram

HTTP_REQUESTS = Counter("portal_http_requests_total", "HTTP-запросы", ["method", "route", "status"])
HTTP_LATENCY = Histogram(
    "portal_http_request_duration_seconds",
    "Время ответа",
    ["method", "route"],
    buckets=(0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
SEARCHES = Counter("portal_searches_total", "Поисковые запросы", ["kind", "empty"])
TICKETS_CREATED = Counter("portal_tickets_created_total", "Созданные заявки", ["source", "free_form"])
RAG_FALLBACKS = Counter("portal_rag_fallback_total", "Ответы без rag-service (по своей базе)", ["operation"])
JOB_RUNS = Counter("portal_job_runs_total", "Запуски фоновых задач", ["job", "result"])
PUSH_SENT = Counter("portal_push_total", "Отправка push", ["result"])
MAIL_SENT = Counter("portal_mail_total", "Отправка писем", ["result"])
