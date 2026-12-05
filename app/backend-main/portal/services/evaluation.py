"""ИИ-11, ИИ-12: точность и время ответа на тестовой выборке реальных обращений (data/eval/testset.csv).

search - выдача поиска портала (как на странице поиска, без записи в журнал): верная услуга первой
и среди 3 первых подсказок. assist - Помощник в текущем режиме (stub / http / gateway): выбранная услуга,
верная услуга среди 3 первых карточек и время ответа. В режиме gateway тексты уходят модели шлюза:
выборка обезличена (ИИ-10).
"""

import csv
import statistics
import time
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.domain.rag import AssistRequest
from portal.domain.user import CurrentUser
from portal.models import Employee, Service
from portal.search.holder import get_index
from portal.search.index import SearchIndex
from portal.services.bot import PROFILE_FIELDS, _assist
from portal.services.profile import load_user
from portal.services.search import rank_query

TOP = 3
MISSES_SHOWN = 20


def read_testset(path: Path) -> list[tuple[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        return [
            (r["text"], r["service_code"])
            for r in csv.DictReader(f)
            if r.get("text") and r.get("service_code")
        ]


def latency(values: list[float]) -> dict[str, float]:
    if not values:
        return {}
    ordered = sorted(values)

    def percentile(p: float) -> float:
        return round(ordered[min(len(ordered) - 1, round(p / 100 * (len(ordered) - 1)))], 1)

    return {
        "mean_ms": round(statistics.fmean(ordered), 1),
        "p50_ms": percentile(50),
        "p95_ms": percentile(95),
        "max_ms": round(ordered[-1], 1),
    }


def share(part: int, whole: int) -> float:
    return round(part / whole, 4) if whole else 0.0


async def eval_user(session: AsyncSession, login: str) -> CurrentUser:
    employee_id = await session.scalar(select(Employee.id).where(Employee.ad_login == login))
    user = await load_user(session, employee_id) if employee_id is not None else None
    if user is None:
        raise ValueError(f"Сотрудник {login} не найден или неактивен")
    return user


async def _search_row(
    session: AsyncSession, user: CurrentUser, index: SearchIndex, text: str
) -> dict[str, Any]:
    ranked, _, _, used_fallback = await rank_query(session, user, index, text)
    return {"shown": [r.service_id for r in ranked], "picked": None, "kind": None, "fallback": used_fallback}


async def _assist_row(session: AsyncSession, user: CurrentUser, text: str) -> dict[str, Any]:
    request = AssistRequest(
        message=text, history=[], auto_fields=PROFILE_FIELDS, business_unit=user.employee.business_unit
    )
    result = await _assist(session, user, request)
    return {
        "shown": [c["service_id"] for c in result.candidates],
        "picked": result.service_id if result.kind in ("service", "clarify") else None,
        "kind": result.kind,
        "fallback": result.meta.get("fallback"),
    }


async def evaluate(
    session: AsyncSession, user: CurrentUser, rows: list[tuple[str, str]], assist: bool = False
) -> dict[str, Any]:
    codes = dict((await session.execute(select(Service.code, Service.id))).all())
    names = {sid: code for code, sid in codes.items()}
    index = await get_index(session)
    details, unknown, timings = [], sorted({c for _, c in rows if c not in codes}), []
    for text, code in rows:
        if code not in codes:
            continue
        expected = codes[code]
        started = time.perf_counter()
        row = await (_assist_row(session, user, text) if assist else _search_row(session, user, index, text))
        timings.append((time.perf_counter() - started) * 1000)
        shown = row["shown"]
        details.append(
            {
                "text": text,
                "expected": code,
                "top": [names.get(sid) for sid in shown[:TOP]],
                "picked": names.get(row["picked"]),
                "kind": row["kind"],
                "first_ok": (row["picked"] if assist else (shown[0] if shown else None)) == expected,
                "top3_ok": expected in shown[:TOP],
                "empty": not shown,
                "fallback": bool(row["fallback"]),
                "ms": round(timings[-1], 1),
            }
        )
    total = len(details)
    kinds: dict[str, int] = {}
    for d in details:
        if d["kind"]:
            kinds[d["kind"]] = kinds.get(d["kind"], 0) + 1
    return {
        "mode": "assist" if assist else "search",
        "login": user.employee.ad_login,
        "total": total,
        "unknown_codes": unknown,
        # assist - выбранная ассистентом услуга, search - первая в выдаче
        "first_correct": share(sum(d["first_ok"] for d in details), total),
        "top3_correct": share(sum(d["top3_ok"] for d in details), total),
        "empty": share(sum(d["empty"] for d in details), total),
        "fallbacks": sum(d["fallback"] for d in details),
        "kinds": kinds,
        "latency": latency(timings),
        "misses": [
            {k: d[k] for k in ("text", "expected", "top", "picked", "kind")}
            for d in details
            if not d["top3_ok"]
        ][:MISSES_SHOWN],
        "rows": details,
    }


def write_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["text", "expected", "top", "picked", "kind", "first_ok", "top3_ok", "empty", "ms"]
        )
        writer.writeheader()
        for row in rows:
            top = " | ".join(code for code in row["top"] if code)
            writer.writerow({**{k: row[k] for k in writer.fieldnames}, "top": top})
