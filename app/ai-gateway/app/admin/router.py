import base64
import json
import logging
import os
import secrets
import time
import uuid
from collections import deque
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.dependencies import require_admin, create_admin_session_token
from app.admin.csrf import create_csrf_token, require_valid_csrf
from app.admin.services import AnalyticsService
from app.db.database import get_db, get_db_write
from app.db.repositories import (
    ChatRepository,
    PromptRepository,
)
from app.dependencies import get_llm_router
from app.exceptions import AllGatewaysFailedError, GatewayError
from app.prompt_renderer import render_prompt
from app.router import LLMRouter
from app.schema import (
    LLMRequest, LLMProvider,
    Message, MessageRole,
    Priority, PromptCreate, PromptUpdate,
)
from app.settings import settings
from app.services.circuit_breaker import circuit_breaker
from app.services.admin_audit import create_admin_audit_log

logger = logging.getLogger(__name__)

CHAT_MAX_IMAGES = 50
CHAT_MAX_IMAGE_BYTES = 128 * 1024 * 1024
CHAT_ALLOWED_IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
CHAT_TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".yaml", ".yml", ".xml",
    ".ini", ".cfg", ".conf", ".log", ".py", ".js", ".ts", ".jsx", ".tsx", ".java",
    ".c", ".h", ".cpp", ".hpp", ".go", ".rs", ".rb", ".php", ".sh", ".bash",
    ".sql", ".html", ".css", ".scss", ".env", ".toml", ".dockerfile", ".gitignore",
}
CHAT_PROVIDERS = [LLMProvider.LOCAL_RAG]
CHAT_PROVIDER_LABELS = {
    LLMProvider.LOCAL_RAG: "local_rag (Ollama)",
}


def _available_chat_providers(llm_router: LLMRouter) -> list[dict]:
    return [
        {"value": p.value, "label": CHAT_PROVIDER_LABELS[p]}
        for p in CHAT_PROVIDERS
        if llm_router.get_gateway(p) is not None
    ]


router = APIRouter(prefix="/admin")

_login_attempts: dict[str, deque] = {}
_LOGIN_LIMIT = 10
_LOGIN_WINDOW = 60


def _check_login_rate(ip: str) -> bool:
    now = time.monotonic()
    cutoff = now - _LOGIN_WINDOW
    bucket = _login_attempts.get(ip)
    if bucket is not None:
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if not bucket:
            del _login_attempts[ip]
            bucket = None
    if bucket is not None and len(bucket) >= _LOGIN_LIMIT:
        return False
    if bucket is None:
        bucket = deque()
        _login_attempts[ip] = bucket
    bucket.append(now)
    return True


templates = Jinja2Templates(directory="app/templates")


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse(
        request, "admin/login.html"
    )


@router.post("/login")
async def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
):
    ip = (
        request.headers.get("X-Real-IP")
        or request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or (request.client.host if request.client else "unknown")
    )
    if not _check_login_rate(ip):
        return templates.TemplateResponse(
            request,
            "admin/login.html",
            {"error": "Слишком много попыток входа. Подождите минуту."},
            status_code=429,
        )

    valid = (
        secrets.compare_digest(username, settings.ADMIN.USERNAME)
        and secrets.compare_digest(
            password,
            settings.ADMIN.PASSWORD.get_secret_value()
        )
    )
    if not valid:
        await create_admin_audit_log(
            actor=username,
            action="login_failed",
            ip_address=request.client.host if request.client else None,
        )
        return templates.TemplateResponse(
            request,
            "admin/login.html",
            {"error": "Неверный логин или пароль"},
            status_code=401,
        )

    session_token = create_admin_session_token(username)
    response = RedirectResponse("/admin/dashboard", status_code=302)
    await create_admin_audit_log(
        actor=username,
        action="login_success",
        ip_address=request.client.host if request.client else None,
    )
    response.set_cookie(
        key="admin_token",
        value=session_token,
        httponly=True,
        max_age=settings.ADMIN.SESSION_TTL,
        samesite=settings.ADMIN.COOKIE_SAMESITE,
        secure=settings.ADMIN.COOKIE_SECURE,
    )
    return response


@router.get("/logout")
async def logout():
    response = RedirectResponse("/admin/login", status_code=302)
    response.delete_cookie(
        "admin_token",
        samesite=settings.ADMIN.COOKIE_SAMESITE,
        secure=settings.ADMIN.COOKIE_SECURE,
    )
    return response


@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    days: int = 7,
    _: str = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    stats = await AnalyticsService.get_dashboard_stats(session, days)
    logs = await AnalyticsService.get_recent_logs(session, limit=20)

    return templates.TemplateResponse(
        request,
        "admin/dashboard.html",
        {
            "stats": stats,
            "logs": logs,
            "days": days,
        }
    )



@router.get("/logs", response_class=HTMLResponse)
async def logs(
    request: Request,
    provider: Optional[str] = None,
    source: Optional[str] = None,
    success: Optional[str] = None,
    limit: int = 50,
    _: str = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    success_filter = None
    if success == "true":
        success_filter = True
    elif success == "false":
        success_filter = False

    logs_data = await AnalyticsService.get_recent_logs(
        session,
        limit=limit,
        provider=provider or None,
        source=source or None,
        success=success_filter,
    )

    # для htmx отдаём только таблицу
    if request.headers.get("HX-Request"):
        return templates.TemplateResponse(
            request,
            "admin/partials/logs_table.html",
            {"logs": logs_data}
        )

    return templates.TemplateResponse(
        request,
        "admin/logs.html",
        {
            "logs": logs_data,
            "filters": {
                "provider": provider,
                "source": source,
                "success": success,
            }
        }
    )

@router.get("/prompts", response_class=HTMLResponse)
async def prompts_list(
    request: Request,
    _: str = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    prompts = await PromptRepository.get_all(session)
    return templates.TemplateResponse(
        request,
        "admin/prompts.html",
        {
            "prompts": prompts,
            "csrf_token": create_csrf_token(_),
        }
    )


@router.get("/prompts/new", response_class=HTMLResponse)
async def prompt_new(
    request: Request,
    admin_token: str = Depends(require_admin),
):
    return templates.TemplateResponse(
        request,
        "admin/prompt_edit.html",
        {
            "prompt": None,
            "csrf_token": create_csrf_token(admin_token),
        }
    )


@router.post("/prompts/new")
async def prompt_create(
    request: Request,
    name: str = Form(...),
    content: str = Form(...),
    description: str = Form(""),
    source: str = Form(""),
    variables: str = Form(""),
    csrf_token: str = Form(...),
    admin_token: str = Depends(require_admin),
    session: AsyncSession = Depends(get_db_write),
):
    require_valid_csrf(admin_token, csrf_token)
    vars_list = [
        v.strip() for v in variables.split(",") if v.strip()
    ]
    prompt = await PromptRepository.create(session, PromptCreate(
        name=name,
        content=content,
        description=description or None,
        source=source or None,
        variables=vars_list or None,
    ))
    await create_admin_audit_log(
        actor=settings.ADMIN.USERNAME,
        action="prompt_create",
        entity_type="prompt",
        entity_id=str(prompt.id),
        ip_address=request.client.host if request.client else None,
    )
    return RedirectResponse("/admin/prompts", status_code=302)


@router.get("/prompts/{prompt_id}", response_class=HTMLResponse)
async def prompt_edit(
    request: Request,
    prompt_id: str,
    admin_token: str = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    prompt = await PromptRepository.get_by_id(session, uuid.UUID(prompt_id))
    if not prompt:
        return RedirectResponse("/admin/prompts", status_code=302)

    stats = await AnalyticsService.get_prompt_stats(session, prompt_id)

    return templates.TemplateResponse(
        request,
        "admin/prompt_edit.html",
        {
            "prompt": prompt,
            "stats": stats,
            "csrf_token": create_csrf_token(admin_token),
        }
    )


@router.post("/prompts/{prompt_id}")
async def prompt_update(
    request: Request,
    prompt_id: str,
    name: str = Form(...),
    content: str = Form(...),
    description: str = Form(""),
    source: str = Form(""),
    variables: str = Form(""),
    csrf_token: str = Form(...),
    admin_token: str = Depends(require_admin),
    session: AsyncSession = Depends(get_db_write),
):
    require_valid_csrf(admin_token, csrf_token)
    vars_list = [
        v.strip() for v in variables.split(",") if v.strip()
    ]
    await PromptRepository.update(
        session,
        uuid.UUID(prompt_id),
        PromptUpdate(
            name=name,
            content=content,
            description=description or None,
            source=source or None,
            variables=vars_list or None,
        )
    )
    await create_admin_audit_log(
        actor=settings.ADMIN.USERNAME,
        action="prompt_update",
        entity_type="prompt",
        entity_id=prompt_id,
        ip_address=request.client.host if request.client else None,
    )
    return RedirectResponse(
        f"/admin/prompts/{prompt_id}", status_code=302
    )


@router.delete("/prompts/{prompt_id}", response_class=HTMLResponse)
async def prompt_delete(
    prompt_id: str,
    csrf_token: str = Query(...),
    admin_token: str = Depends(require_admin),
    session: AsyncSession = Depends(get_db_write),
):
    require_valid_csrf(admin_token, csrf_token)
    await PromptRepository.delete(session, uuid.UUID(prompt_id))
    await create_admin_audit_log(
        actor=settings.ADMIN.USERNAME,
        action="prompt_delete",
        entity_type="prompt",
        entity_id=prompt_id,
    )
    return HTMLResponse("")


@router.get("/playground", response_class=HTMLResponse)
async def playground(
    request: Request,
    prompt_id: Optional[str] = None,
    admin_token: str = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
    llm_router: LLMRouter = Depends(get_llm_router),
):
    prompts = await PromptRepository.get_all(session)
    selected_prompt = None

    if prompt_id:
        selected_prompt = await PromptRepository.get_by_id(
            session, uuid.UUID(prompt_id)
        )

    return templates.TemplateResponse(
        request,
        "admin/playground.html",
        {
            "prompts": prompts,
            "selected_prompt": selected_prompt,
            "providers": list(llm_router.get_available_providers()),
            "priorities": [p.value for p in Priority],
            "csrf_token": create_csrf_token(admin_token),
        }
    )


@router.post("/playground/run", response_class=HTMLResponse)
async def playground_run(
    request: Request,
    prompt_id: str = Form(""),
    variables: str = Form("{}"),
    user_message: str = Form(...),
    history: str = Form("[]"),
    provider: str = Form("auto"),
    model: str = Form(""),
    temperature: float = Form(0.7),
    max_tokens: int = Form(20000),
    priority: str = Form("balanced"),
    csrf_token: str = Form(...),
    admin_token: str = Depends(require_admin),
    session: AsyncSession = Depends(get_db_write),
    llm_router: LLMRouter = Depends(get_llm_router),
):
    require_valid_csrf(admin_token, csrf_token)
    try:
        try:
            vars_dict = json.loads(variables, strict=False) if variables else {}
        except json.JSONDecodeError:
            vars_dict = {}
        try:
            current_history = json.loads(history, strict=False) if history else []
        except json.JSONDecodeError:
            current_history = []

        messages = []
        rendered_prompt = None

        if prompt_id:
            prompt = await PromptRepository.get_by_id(session, uuid.UUID(prompt_id))
            if prompt:
                # рендерим заново на каждое сообщение, переменные могли поменяться
                rendered_prompt = render_prompt(prompt.content, vars_dict)
                system_content = rendered_prompt

                if current_history and current_history[0].get("role") == "system":
                    current_history[0]["content"] = system_content
                    messages = current_history
                else:
                    messages = [{"role": MessageRole.SYSTEM, "content": system_content}] + current_history
        else:
            messages = current_history

        messages.append({"role": MessageRole.USER, "content": user_message})

        llm_request = LLMRequest(
            messages=[Message(**m) for m in messages],
            provider=LLMProvider(provider),
            model=model or None,
            temperature=temperature,
            max_tokens=max_tokens,
            priority=Priority(priority),
            source="admin_playground",
        )

        start = time.monotonic()
        llm_response = await llm_router.route(llm_request)
        latency = int((time.monotonic() - start) * 1000)

        messages.append({
            "role": MessageRole.ASSISTANT,
            "content": llm_response.content
        })

        return templates.TemplateResponse(
            request,
            "admin/partials/playground_result.html",
            {
                "messages": messages[1:] if messages[0]["role"] == "system" else messages,
                "full_history_json": json.dumps(messages),
                "usage": llm_response.usage,
                "latency": latency,
                "provider": llm_response.provider,
                "model": llm_response.model,
            }
        )

    except Exception as e:
        return templates.TemplateResponse(
            request, "admin/partials/playground_result.html", {"error": str(e)}
        )
@router.get("/playground/prompt-info", response_class=HTMLResponse)
async def playground_prompt_info(
    request: Request,
    prompt_id: str = "",
    _: str = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
):
    prompt = None
    if prompt_id:
        try:
            prompt = await PromptRepository.get_by_id(
                session, uuid.UUID(prompt_id)
            )
        except ValueError:
            pass

    return templates.TemplateResponse(
        request,
        "admin/partials/prompt_info.html",
        {"prompt": prompt}
    )


@router.get("/chat", response_class=HTMLResponse)
async def local_chat(
    request: Request,
    admin_token: str = Depends(require_admin),
    session: AsyncSession = Depends(get_db_write),
    llm_router: LLMRouter = Depends(get_llm_router),
):
    available_providers = _available_chat_providers(llm_router)

    sessions = await ChatRepository.list_sessions(session)
    active_session = sessions[0] if sessions else None
    if available_providers and active_session is None:
        active_session = await ChatRepository.create_session(
            session, provider=available_providers[0]["value"]
        )
        sessions = [active_session]

    messages = (
        await ChatRepository.get_messages(session, active_session.id)
        if active_session else []
    )
    gateway = (
        llm_router.get_gateway(LLMProvider(active_session.provider))
        if active_session else None
    )

    return templates.TemplateResponse(
        request,
        "admin/chat.html",
        {
            "available": bool(available_providers),
            "available_providers": available_providers,
            "model": gateway.default_model if gateway else None,
            "max_images": CHAT_MAX_IMAGES,
            "csrf_token": create_csrf_token(admin_token),
            "sessions": sessions,
            "active_session": active_session,
            "messages": messages,
        }
    )


@router.get("/chat/{session_id}", response_class=HTMLResponse)
async def local_chat_open(
    request: Request,
    session_id: uuid.UUID,
    admin_token: str = Depends(require_admin),
    session: AsyncSession = Depends(get_db_write),
    llm_router: LLMRouter = Depends(get_llm_router),
):
    available_providers = _available_chat_providers(llm_router)
    sessions = await ChatRepository.list_sessions(session)
    active_session = await ChatRepository.get_session(session, session_id)
    if active_session is None:
        raise HTTPException(404, "Chat session not found")

    messages = await ChatRepository.get_messages(session, active_session.id)
    gateway = llm_router.get_gateway(LLMProvider(active_session.provider))

    return templates.TemplateResponse(
        request,
        "admin/chat.html",
        {
            "available": bool(available_providers),
            "available_providers": available_providers,
            "model": gateway.default_model if gateway else None,
            "max_images": CHAT_MAX_IMAGES,
            "csrf_token": create_csrf_token(admin_token),
            "sessions": sessions,
            "active_session": active_session,
            "messages": messages,
        }
    )


@router.post("/chat/new")
async def local_chat_new(
    provider: str = Form(...),
    csrf_token: str = Form(...),
    admin_token: str = Depends(require_admin),
    session: AsyncSession = Depends(get_db_write),
    llm_router: LLMRouter = Depends(get_llm_router),
):
    require_valid_csrf(admin_token, csrf_token)
    if provider not in {p.value for p in CHAT_PROVIDERS} or not llm_router.get_gateway(LLMProvider(provider)):
        raise HTTPException(400, "Unknown or unconfigured provider")
    chat_session = await ChatRepository.create_session(session, provider=provider)
    return RedirectResponse(f"/admin/chat/{chat_session.id}", status_code=303)


@router.post("/chat/{session_id}/delete")
async def local_chat_delete(
    session_id: uuid.UUID,
    csrf_token: str = Form(...),
    admin_token: str = Depends(require_admin),
    session: AsyncSession = Depends(get_db_write),
):
    require_valid_csrf(admin_token, csrf_token)
    await ChatRepository.delete_session(session, session_id)
    return RedirectResponse("/admin/chat", status_code=303)


@router.post("/chat/{session_id}/send", response_class=HTMLResponse)
async def local_chat_send(
    request: Request,
    session_id: uuid.UUID,
    user_message: str = Form(""),
    files: list[UploadFile] = File(default=[]),
    temperature: float = Form(0.7),
    max_tokens: int = Form(8000),
    enable_thinking: bool = Form(False),
    csrf_token: str = Form(...),
    admin_token: str = Depends(require_admin),
    session: AsyncSession = Depends(get_db_write),
    llm_router: LLMRouter = Depends(get_llm_router),
):
    require_valid_csrf(admin_token, csrf_token)

    chat_session = await ChatRepository.get_session(session, session_id)
    if chat_session is None:
        return templates.TemplateResponse(
            request, "admin/partials/chat_result.html",
            {"error": "Чат не найден — возможно, был удалён"}
        )

    gateway = llm_router.get_gateway(LLMProvider(chat_session.provider))
    if gateway is None:
        return templates.TemplateResponse(
            request, "admin/partials/chat_result.html",
            {"error": f"Провайдер {chat_session.provider} не настроен"}
        )

    try:
        uploaded = [f for f in files if f.filename]
        if len(uploaded) > CHAT_MAX_IMAGES:
            raise ValueError(f"Можно приложить не больше {CHAT_MAX_IMAGES} файлов")

        content_parts = []
        if user_message:
            content_parts.append({"type": "text", "text": user_message})

        for upload in uploaded:
            raw = await upload.read()
            if len(raw) > CHAT_MAX_IMAGE_BYTES:
                raise ValueError(
                    f"Файл {upload.filename} больше "
                    f"{CHAT_MAX_IMAGE_BYTES // (1024 * 1024)} МБ"
                )
            ext = os.path.splitext(upload.filename or "")[1].lower()
            if upload.content_type in CHAT_ALLOWED_IMAGE_TYPES:
                data_url = f"data:{upload.content_type};base64,{base64.b64encode(raw).decode()}"
                content_parts.append({"type": "image_url", "image_url": {"url": data_url}})
            elif (
                (upload.content_type or "").startswith("text/")
                or ext in CHAT_TEXT_EXTENSIONS
                or upload.content_type in {"application/json", "application/xml"}
            ):
                try:
                    text = raw.decode("utf-8")
                except UnicodeDecodeError:
                    raise ValueError(f"Файл {upload.filename} не в UTF-8 — не могу прочитать как текст")
                content_parts.append({
                    "type": "text",
                    "text": f"--- файл: {upload.filename} ---\n{text}\n--- конец файла: {upload.filename} ---",
                })
            else:
                raise ValueError(
                    f"Неподдерживаемый тип файла: {upload.filename} "
                    f"({upload.content_type or 'неизвестно'}). Поддерживаются изображения и текстовые файлы."
                )

        if not content_parts:
            raise ValueError("Пустое сообщение — введите текст или приложите файл")

        # без вложений храним просто строку
        new_content = content_parts if uploaded else user_message

        history = await ChatRepository.get_messages(session, session_id)
        wire_messages = [{"role": m.role, "content": m.content} for m in history]
        wire_messages.append({"role": MessageRole.USER, "content": new_content})

        await ChatRepository.add_message(session, session_id, MessageRole.USER.value, new_content)

        if chat_session.title == "Новый чат" and user_message:
            await ChatRepository.rename_session(
                session, session_id, user_message[:60]
            )

        start = time.monotonic()
        content, usage, model_used = await gateway.complete_multimodal(
            messages=wire_messages,
            temperature=temperature,
            max_tokens=max_tokens,
            disable_thinking=not enable_thinking,
        )
        latency = int((time.monotonic() - start) * 1000)

        await ChatRepository.add_message(
            session, session_id, MessageRole.ASSISTANT.value, content
        )

        messages = await ChatRepository.get_messages(session, session_id)
        sessions = await ChatRepository.list_sessions(session)

        return templates.TemplateResponse(
            request,
            "admin/partials/chat_result.html",
            {
                "messages": messages,
                "usage": usage,
                "latency": latency,
                "model": model_used,
                "sessions": sessions,
                "active_session_id": session_id,
                "csrf_token": create_csrf_token(admin_token),
            }
        )

    except (GatewayError, AllGatewaysFailedError, ValueError) as e:
        return templates.TemplateResponse(
            request, "admin/partials/chat_result.html", {"error": str(e)}
        )


@router.get("/health", response_class=HTMLResponse)
async def admin_health(
    request: Request,
    _: str = Depends(require_admin),
    llm_router: LLMRouter = Depends(get_llm_router),
):
    providers = {}
    for provider, gateway in llm_router._gateways.items():
        available, error = await gateway.health_check()
        providers[provider] = {
            "available": available,
            "model": gateway.default_model,
            "error": error,
            "circuit_state": circuit_breaker.state_for(provider).value,
        }

    return templates.TemplateResponse(
        request,
        "admin/health.html",
        {"providers": providers}
    )
