from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Настройки сервиса. Все значения переопределяются переменными окружения."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Сервисный портал 2.0"
    environment: str = "dev"

    database_url: str = "postgresql+asyncpg://portal:portal@localhost:5432/portal"
    db_pool_size: int = 10
    db_null_pool: bool = False
    redis_url: str = "redis://localhost:6379/0"

    # Вход: demo - выбор тестовой персоны, header - логин из заголовка SSO-прокси
    auth_mode: str = "demo"
    auth_header: str = "X-Remote-User"
    secret_key: str = "change-me"
    session_cookie: str = "portal_session"
    session_ttl_hours: int = 12
    cookie_secure: bool = False
    cors_origins: str = "http://localhost:5173"
    public_base_url: str = "http://localhost:5173"
    internal_api_key: str = "change-me-internal"

    # Внешние системы
    itilium_mode: str = "stub"
    itilium_url: str = ""
    itilium_token: str = ""
    stub_progress_minutes: int = 10

    rag_mode: str = "stub"
    rag_url: str = ""
    rag_api_key: str = ""
    rag_suggest_timeout_ms: int = 300
    rag_search_timeout_ms: int = 1500
    rag_assist_timeout_s: float = 5.0

    # Помощник через ai-gateway (RAG_MODE=gateway): поиск свой, ответ - модель шлюза.
    # Тексты сотрудников уходят только в local_rag: внешним провайдерам их отдавать нельзя.
    ai_gateway_url: str = ""
    ai_gateway_api_key: str = ""
    ai_gateway_provider: str = "local_rag"
    ai_gateway_prompt_name: str = "portal_assistant"
    ai_gateway_prompt_source: str = "portal"
    ai_gateway_timeout_s: float = 20.0
    # ИИ-2/ИИ-3: если лексический поиск не нашёл услугу, модель выбирает до 3 услуг из каталога.
    # Выключатель на случай, если локальная модель недоступна: поиск продолжит работать как раньше.
    ai_gateway_classify: bool = True
    ai_gateway_classify_limit: int = 3
    # Векторный поиск портала через /api/embeddings шлюза. Выключен по умолчанию:
    # включаем после замера на testset.csv и только с локальной моделью эмбеддингов.
    rag_vector_enabled: bool = False
    rag_vector_model: str = "bge-m3"
    rag_vector_timeout_ms: int = 1500

    # Почта: stub - письма пишутся в лог, smtp - отправка через SMTP-сервер
    mail_mode: str = "stub"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "portal@example.local"
    smtp_starttls: bool = True
    smtp_ssl: bool = False
    smtp_timeout_s: float = 10.0
    # Файл корпоративного CA для проверки сертификата SMTP (по умолчанию - системные CA)
    smtp_ca_file: str = ""

    # Подтягивать оргструктуру и каталог из data/ при каждом запуске migrate (удобно на демо-стенде).
    # Правки каталога через админку для услуг из структуры каталога при этом перезаписываются.
    sync_reference_data: bool = False

    org_source: str = "csv"
    org_csv_dir: Path = BASE_DIR / "data" / "demo"
    catalog_xlsx: Path = BASE_DIR / "data" / "catalog" / "catalog_2025.xlsx"

    # Поиск
    search_weight_relevance: float = 0.6
    search_weight_popularity: float = 0.3
    search_weight_history: float = 0.1
    search_empty_threshold: float = 0.5
    search_min_relevance: float = 0.3
    search_limit: int = 5
    finance_penalty: float = 0.5
    history_months: int = 6
    # Поисковая сессия: поиски сотрудника с паузами не дольше N минут, до подачи заявки.
    # Тот же запрос внутри окна - тот же поиск (смена сортировки, обновление выдачи)
    search_session_minutes: int = 30

    # Внешние ссылки каталога
    idm_url: str = "https://idm.example.local"
    water_url: str = "https://water.example.local"
    car_url: str = "https://uat.example.local"

    # Вложения: фото до 10 МБ
    upload_dir: Path = Path("/data/uploads")
    upload_max_mb: int = 10
    upload_types: str = "image/jpeg,image/png,image/webp,image/heic,image/heif,application/pdf,text/plain"
    # Загруженные, но не прикреплённые к заявке: квота на сотрудника и срок хранения
    # (дольше 7 дней жизни черновика на телефоне, МФТ-11)
    upload_pending_max_files: int = 20
    upload_pending_max_mb: int = 100
    upload_orphan_hours: int = 192

    # Web Push
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:portal@example.local"

    # Фоновые задачи
    scheduler_enabled: bool = False
    status_sync_minutes: int = 5
    org_sync_hour: int = 4
    popularity_hour: int = 3

    quarter_close_hour: int = 1
    coffee_match_hour: int = 6

    # Модули версий 2 и 3: при выключенном модуле его API отвечает 404, главная работает без него
    module_recognition: bool = True
    module_coffee: bool = True
    # Часовой пояс времени в уведомлениях: площадки Уралхима в Перми и Березниках - UTC+5
    display_utc_offset_hours: int = 5

    # Признание: значения регламента HR - допущения до его утверждения
    grains_per_thanks: int = 10
    thanks_min_chars: int = 100
    thanks_pair_limit: int = 2
    thanks_daily_limit: int = 5
    thanks_similarity: float = 0.8
    leaders_per_quarter: int = 3
    manual_grant_max: int = 1000
    # Основания ручного начисления через «;»
    manual_grant_reasons: str = (
        "Наставничество;Рационализаторское предложение;Победа в профессиональном конкурсе;"
        "Участие в корпоративной волонтёрской акции;Особое достижение по решению руководства"
    )
    # Какой уровень оргструктуры считается департаментом для ФТ-30: 0 - корень бизнес-единицы,
    # 1 - его прямые подразделения (дирекции). Допущение до ответа на ОВ-3
    thanks_department_level: int = 1
    # Товары мерча: цены, размеры, остатки (python -m portal.cli import-merch)
    merch_catalog: Path = BASE_DIR / "data" / "merch" / "merch.json"

    # Кофе-встречи: без повторов пар за N месяцев
    coffee_repeat_months: int = 6

    log_json: bool = False
    log_level: str = "INFO"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def upload_type_set(self) -> set[str]:
        return {t.strip() for t in self.upload_types.split(",") if t.strip()}

    @property
    def manual_grant_reason_list(self) -> list[str]:
        return [r.strip() for r in self.manual_grant_reasons.split(";") if r.strip()]
