"""Команды обслуживания: python -m portal.cli <команда>.

bootstrap          миграции и (при DEMO_SEED=true) демо-данные, если БД пустая
migrate            alembic upgrade head
seed [--reset]     каталог, сотрудники, дерево Помощника, новости, демо-заявки, признание, кофе
import-catalog     только каталог из data/catalog/catalog_2025.xlsx
import-employees   только оргструктура из OrgSource (CSV)
popularity         пересчёт популярности
sync-tickets       забрать изменения статусов из Итилиума
cleanup-attachments  удалить вложения, не прикреплённые к заявке за UPLOAD_ORPHAN_HOURS
close-quarter [--quarter 2026-Q4]  итоги квартала: выдать согласованные благодарности
import-merch [--set-stock]  товары мерча из data/merch/merch.json; остаток - только новым или с --set-stock
coffee-match       подобрать пары для кофе-встреч
coffee-followup    вопрос «Встреча состоялась?» участникам прошедших встреч
sync-reference     оргструктура, каталог и дерево Помощника из data/ (заявки не трогаются)
assistant-check "текст"  вопрос Помощнику через текущий режим (gateway / http / stub)
eval-assistant [--testset data/eval/testset.csv] [--assist] [--login kuznetsov.d] [--out rows.csv]
                   точность (верная услуга в 3 первых, ИИ-12) и время ответа (ИИ-11) на выборке Итилиум
export-openapi     записать openapi.json
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from portal.config import get_settings
from portal.db import dispose_engine, session_factory
from portal.observability.logging_setup import setup_logging
from portal.settings import BASE_DIR


def migrate() -> None:
    from alembic import command
    from alembic.config import Config

    config = Config(str(BASE_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BASE_DIR / "migrations"))
    command.upgrade(config, "head")


async def seed(reset: bool = False) -> dict:
    from portal.integrations.orgsource.provider import get_org_source
    from portal.seed.importers import (
        import_bot_tree,
        import_catalog,
        import_news,
        reset_demo,
        seed_demo_activity,
    )
    from portal.seed.recognition_demo import seed_recognition_demo
    from portal.services.org import sync_org
    from portal.services.stats import recompute_popularity

    settings = get_settings()
    report: dict = {}
    async with session_factory()() as session:
        if reset:
            await reset_demo(session)
        report["org"] = await sync_org(session, get_org_source())
        report["catalog"] = await import_catalog(session, settings.catalog_xlsx)
        report["bot_nodes"] = await import_bot_tree(session)
        report["news"] = await import_news(session)
        report["demo_tickets"] = await seed_demo_activity(session)
        report["recognition_coffee"] = await seed_recognition_demo(session)
        report["popularity"] = await recompute_popularity(session)
    return report


async def sync_reference() -> dict:
    """Оргструктура, каталог и дерево Помощника из data/ и кода; заявки и прочие данные не трогаются."""
    from portal.integrations.orgsource.provider import get_org_source
    from portal.seed.importers import import_bot_tree, import_catalog
    from portal.services.org import sync_org

    settings = get_settings()
    async with session_factory()() as session:
        return {
            "org": await sync_org(session, get_org_source()),
            "catalog": await import_catalog(session, settings.catalog_xlsx),
            "bot_nodes": await import_bot_tree(session),
        }


async def assistant_check(text: str) -> dict:
    """Один запрос Помощнику тем же путём, что и из чата: проверка связки с ai-gateway."""
    from dataclasses import asdict

    from portal.domain.rag import AssistRequest
    from portal.integrations.gateway.provider import get_gateway
    from portal.integrations.gateway.rag_client import GatewayRagClient
    from portal.integrations.rag.stub_client import StubRagClient
    from portal.search.holder import get_index
    from portal.services.bot import PROFILE_FIELDS, _candidates, _kb

    settings = get_settings()
    request = AssistRequest(message=text, history=[], auto_fields=PROFILE_FIELDS)
    async with session_factory()() as session:
        index, candidates, kb = await get_index(session), await _candidates(session, None), await _kb(session)
        gateway = get_gateway()
        if gateway is None:
            result = await StubRagClient(index, candidates, kb, settings.search_empty_threshold).assist(
                request
            )
            return {"mode": settings.rag_mode, "result": asdict(result)}
        client = GatewayRagClient(
            index, candidates, kb, settings.search_empty_threshold, gateway, settings.ai_gateway_provider
        )
        result = await client.assist(request)
        return {"mode": "gateway", "provider": settings.ai_gateway_provider, "result": asdict(result)}


async def eval_assistant(testset: Path, assist: bool, login: str, out: Path | None) -> dict:
    """Замер на тестовой выборке. --assist - через Помощник в текущем режиме: при gateway тексты
    выборки (обезличенные) уходят модели шлюза."""
    from portal.services.evaluation import eval_user, evaluate, read_testset, write_rows

    rows = read_testset(testset)
    async with session_factory()() as session:
        user = await eval_user(session, login)
        report = await evaluate(session, user, rows, assist=assist)
    if out is not None:
        write_rows(out, report["rows"])
    report.pop("rows")
    report["rag_mode"] = get_settings().rag_mode
    return report


async def _is_empty() -> bool:
    from portal.seed.importers import is_empty

    async with session_factory()() as session:
        return await is_empty(session)


async def _run_async(coro):
    try:
        return await coro
    finally:
        await dispose_engine()
        from portal.redis_client import close_redis

        await close_redis()


def _print(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    # Логи - в stderr, чтобы stdout команды оставался чистым JSON
    setup_logging(settings.log_level, settings.log_json, stream=sys.stderr)
    parser = argparse.ArgumentParser(prog="portal.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("bootstrap")
    sub.add_parser("migrate")
    seed_parser = sub.add_parser("seed")
    seed_parser.add_argument("--reset", action="store_true", help="очистить заявки, журналы и избранное")
    sub.add_parser("import-catalog")
    sub.add_parser("import-employees")
    sub.add_parser("popularity")
    sub.add_parser("sync-tickets")
    sub.add_parser("cleanup-attachments")
    close_parser = sub.add_parser("close-quarter")
    close_parser.add_argument("--quarter", default=None)
    merch_parser = sub.add_parser("import-merch")
    merch_parser.add_argument("--set-stock", action="store_true", help="перезаписать остатки из файла")
    sub.add_parser("coffee-match")
    sub.add_parser("coffee-followup")
    sub.add_parser("sync-reference")
    check_parser = sub.add_parser("assistant-check")
    check_parser.add_argument("text")
    eval_parser = sub.add_parser("eval-assistant")
    eval_parser.add_argument("--testset", default=str(BASE_DIR / "data" / "eval" / "testset.csv"))
    eval_parser.add_argument("--assist", action="store_true", help="через Помощник, а не выдачу поиска")
    eval_parser.add_argument(
        "--login", default="kuznetsov.d", help="сотрудник: БЕ, история заявок, финансовая функция"
    )
    eval_parser.add_argument("--out", default=None, help="CSV с результатом по каждому обращению")
    openapi_parser = sub.add_parser("export-openapi")
    openapi_parser.add_argument("--out", default=str(BASE_DIR / "openapi.json"))
    args = parser.parse_args(argv)

    if args.command == "migrate":
        migrate()
    elif args.command == "bootstrap":
        migrate()
        if os.environ.get("DEMO_SEED", "false").lower() == "true" and asyncio.run(_run_async(_is_empty())):
            _print(asyncio.run(_run_async(seed())))
        elif settings.sync_reference_data:
            _print(asyncio.run(_run_async(sync_reference())))
    elif args.command == "seed":
        _print(asyncio.run(_run_async(seed(reset=args.reset))))
    elif args.command == "import-catalog":
        from portal.seed.importers import import_catalog

        async def run():
            async with session_factory()() as session:
                return await import_catalog(session, settings.catalog_xlsx)

        _print(asyncio.run(_run_async(run())))
    elif args.command == "import-employees":
        from portal.integrations.orgsource.provider import get_org_source
        from portal.services.org import sync_org

        async def run():
            async with session_factory()() as session:
                return await sync_org(session, get_org_source())

        _print(asyncio.run(_run_async(run())))
    elif args.command == "popularity":
        from portal.services.stats import recompute_popularity

        async def run():
            async with session_factory()() as session:
                return await recompute_popularity(session)

        _print(asyncio.run(_run_async(run())))
    elif args.command == "close-quarter":
        from portal.services.recognition import release_quarter

        async def run():
            async with session_factory()() as session:
                return await release_quarter(session, args.quarter)

        _print(asyncio.run(_run_async(run())))
    elif args.command == "import-merch":
        from portal.services.merch import import_merch

        async def run():
            async with session_factory()() as session:
                _, report = await import_merch(session, settings.merch_catalog, set_stock=args.set_stock)
                await session.commit()
                return report

        _print(asyncio.run(_run_async(run())))
    elif args.command == "sync-reference":
        _print(asyncio.run(_run_async(sync_reference())))
    elif args.command == "assistant-check":
        _print(asyncio.run(_run_async(assistant_check(args.text))))
    elif args.command == "eval-assistant":
        out = Path(args.out) if args.out else None
        _print(asyncio.run(_run_async(eval_assistant(Path(args.testset), args.assist, args.login, out))))
    elif args.command == "coffee-match":
        from portal.jobs.scheduler import coffee_match

        _print(asyncio.run(_run_async(coffee_match())))
    elif args.command == "coffee-followup":
        from portal.jobs.scheduler import coffee_followup

        _print(asyncio.run(_run_async(coffee_followup())))
    elif args.command == "sync-tickets":
        from portal.jobs.scheduler import sync_ticket_statuses

        _print({"updated": asyncio.run(_run_async(sync_ticket_statuses()))})
    elif args.command == "cleanup-attachments":
        from portal.jobs.scheduler import cleanup_attachments

        _print({"deleted": asyncio.run(_run_async(cleanup_attachments()))})
    elif args.command == "export-openapi":
        from portal.main import app

        Path(args.out).write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=2), encoding="utf-8")
        print(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
