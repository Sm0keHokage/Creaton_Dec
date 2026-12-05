#!/usr/bin/env bash
# Создаёт кофе-пары для всех активных сотрудников на демо-стенде.
#
# Использование:
#   ./scripts/coffee-pair-all.sh
#   SEED=42 ./scripts/coffee-pair-all.sh
#   PERSONAS_ONLY=1 ./scripts/coffee-pair-all.sh
#   ./scripts/coffee-pair-personas.sh
#   MEETING=2026-12-10T15:00:00+05:00 ./scripts/coffee-pair-all.sh
#
# Скрипт:
#   - включает участие в кофе-встречах всем активным сотрудникам;
#   - закрывает прежние активные пары;
#   - случайно перемешивает сотрудников и разбивает на пары;
#   - по возможности избегает пар внутри одного департамента и недавних повторов;
#   - отправляет обоим приглашение «Новая пара для кофе».
#
# Если сотрудников нечётное число, один остаётся без пары — это нормально.
# MEETING — необязательное общее время встречи в ISO 8601 с часовым поясом.
# SEED — необязательное зерно, чтобы повторить то же распределение.
set -euo pipefail

MEETING="${MEETING:-}"
FORMAT="${FORMAT:-online}"
SEED="${SEED:-}"
SHUFFLES="${SHUFFLES:-300}"
PERSONAS_ONLY="${PERSONAS_ONLY:-0}"
SSH_TARGET="${SSH_TARGET:-root@185.20.225.245}"
STAND_DIR="${STAND_DIR:-/srv/creaton_dec}"

if [ "$FORMAT" != "online" ] && [ "$FORMAT" != "onsite" ]; then
  echo "FORMAT должен быть online или onsite" >&2
  exit 2
fi
if [ "$PERSONAS_ONLY" != "0" ] && [ "$PERSONAS_ONLY" != "1" ]; then
  echo "PERSONAS_ONLY должен быть 0 или 1" >&2
  exit 2
fi
if [ -n "$SEED" ] && [[ ! "$SEED" =~ ^[0-9]+$ ]]; then
  echo "SEED должен быть целым числом" >&2
  exit 2
fi
if [[ ! "$SHUFFLES" =~ ^[0-9]+$ ]]; then
  echo "SHUFFLES должен быть целым числом" >&2
  exit 2
fi

remote_cmd="cd $(printf '%q' "$STAND_DIR") && docker compose exec -T \
  -e PAIR_MEETING=$(printf '%q' "$MEETING") \
  -e PAIR_FORMAT=$(printf '%q' "$FORMAT") \
  -e PAIR_SEED=$(printf '%q' "$SEED") \
  -e PAIR_SHUFFLES=$(printf '%q' "$SHUFFLES") \
  -e PAIR_PERSONAS_ONLY=$(printf '%q' "$PERSONAS_ONLY") \
  backend python -"

ssh "$SSH_TARGET" "$remote_cmd" <<'PY'
import asyncio
import json
import os
import random
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from portal.clock import utcnow
from portal.config import get_settings
from portal.db import dispose_engine, session_factory
from portal.models import ACTIVE_PAIR_STATUSES, CoffeePair, CoffeeProfile, Employee
from portal.services.notifications import notify, send_pending_push
from portal.services.recognition import department_map
from portal.settings import BASE_DIR

MEETING = os.environ.get("PAIR_MEETING", "").strip()
FORMAT = os.environ.get("PAIR_FORMAT", "online").strip()
SEED = os.environ.get("PAIR_SEED", "").strip()
SHUFFLES = max(int(os.environ.get("PAIR_SHUFFLES", "300")), 1)
PERSONAS_ONLY = os.environ.get("PAIR_PERSONAS_ONLY", "0") == "1"


class PairError(Exception):
    pass


def parse_meeting(value: str) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PairError(f"MEETING не разобран как ISO 8601: {value!r}") from exc
    if moment.tzinfo is None:
        raise PairError("В MEETING нужен часовой пояс, например 2026-12-10T15:00:00+05:00")
    return moment.astimezone(UTC)


def site_key(employee: Employee) -> str:
    return (employee.site or "").strip().casefold()


async def main() -> None:
    meeting_at = parse_meeting(MEETING)
    settings = get_settings()
    now = utcnow()
    rnd = random.Random(int(SEED) if SEED else None)

    try:
        async with session_factory()() as session:
            employees = list(
                (
                    await session.scalars(
                        select(Employee).where(Employee.is_active.is_(True)).order_by(Employee.id)
                    )
                ).all()
            )
            missing_personas: list[str] = []
            if PERSONAS_ONLY:
                personas_path = BASE_DIR / "data" / "demo" / "personas.json"
                if not personas_path.exists():
                    raise PairError(f"Нет файла тестовых персон: {personas_path}")
                persona_logins = {
                    item["ad_login"] for item in json.loads(personas_path.read_text(encoding="utf-8"))
                }
                found = {employee.ad_login for employee in employees}
                missing_personas = sorted(persona_logins - found)
                employees = [employee for employee in employees if employee.ad_login in persona_logins]
            if len(employees) < 2:
                raise PairError("Нужно хотя бы два активных сотрудника")

            roots = await department_map(session)
            recent_since = now - timedelta(days=30 * settings.coffee_repeat_months)
            recent = {
                frozenset((a, b))
                for a, b in (
                    await session.execute(
                        select(CoffeePair.employee_a, CoffeePair.employee_b).where(
                            CoffeePair.created_at >= recent_since
                        )
                    )
                ).all()
            }

            def root_of(employee: Employee) -> int | None:
                department_id = employee.department_id
                if department_id is None:
                    return None
                return roots.get(department_id, department_id)

            def pair_score(order: list[Employee]) -> int:
                score = 0
                for index in range(0, len(order) - 1, 2):
                    first, second = order[index], order[index + 1]
                    if root_of(first) is not None and root_of(first) == root_of(second):
                        score += 100
                    if frozenset((first.id, second.id)) in recent:
                        score += 10
                    if FORMAT == "onsite" and site_key(first) != site_key(second):
                        score += 100
                return score

            # Несколько перемешиваний: остаётся случайность, но меньше пар внутри департамента
            best_order = employees[:]
            rnd.shuffle(best_order)
            best_score = pair_score(best_order)
            for _ in range(SHUFFLES):
                candidate = employees[:]
                rnd.shuffle(candidate)
                score = pair_score(candidate)
                if score < best_score:
                    best_order, best_score = candidate, score
                    if score == 0:
                        break

            # Участие включаем всем: иначе половина людей увидит только экран «Участвовать»
            for employee in employees:
                profile = await session.get(CoffeeProfile, employee.id)
                if profile is None:
                    profile = CoffeeProfile(
                        employee_id=employee.id,
                        enabled=True,
                        frequency="monthly",
                        format=FORMAT,
                        interests=[],
                        visibility="all",
                        channel="portal",
                        priority=False,
                    )
                    session.add(profile)
                else:
                    profile.enabled = True
                    profile.paused_until = None
                    profile.format = FORMAT

            # Старые активные пары закрываем, чтобы у человека не было двух встреч сразу
            old_pairs = (
                await session.scalars(
                    select(CoffeePair).where(CoffeePair.status.in_(ACTIVE_PAIR_STATUSES))
                )
            ).all()
            for pair in old_pairs:
                pair.status = "expired"
                pair.updated_at = now

            created: list[dict] = []
            unmatched: list[dict] = []
            notifications = []
            same_department = 0
            cross_site = 0
            recent_pairs = 0
            for index in range(0, len(best_order) - 1, 2):
                first, second = best_order[index], best_order[index + 1]
                if root_of(first) is not None and root_of(first) == root_of(second):
                    same_department += 1
                if FORMAT == "onsite" and site_key(first) != site_key(second):
                    cross_site += 1
                if frozenset((first.id, second.id)) in recent:
                    recent_pairs += 1
                pair = CoffeePair(
                    period=now.date().isoformat(),
                    employee_a=first.id,
                    employee_b=second.id,
                    status="scheduled" if meeting_at else "proposed",
                    format=FORMAT,
                    meeting_at=meeting_at,
                    proposed_by=first.id if meeting_at else None,
                    created_at=now,
                    updated_at=now,
                )
                session.add(pair)
                await session.flush()
                for me, partner in ((first, second), (second, first)):
                    if meeting_at:
                        body = f"{partner.fio}: встреча {meeting_at:%d.%m %H:%M} (UTC)"
                    else:
                        body = f"{partner.fio}: предложите время встречи"
                    notifications.append(
                        await notify(
                            session,
                            me.id,
                            "coffee_pair",
                            "Новая пара для кофе",
                            body,
                            url="/coffee",
                            payload={"pair_id": pair.id},
                        )
                    )
                created.append(
                    {
                        "pair_id": pair.id,
                        "a": {"login": first.ad_login, "fio": first.fio},
                        "b": {"login": second.ad_login, "fio": second.fio},
                    }
                )

            if len(best_order) % 2:
                last = best_order[-1]
                unmatched.append({"login": last.ad_login, "fio": last.fio})

            await session.commit()
            await send_pending_push(session, notifications)

            result = {
                "scope": "personas" if PERSONAS_ONLY else "all",
                "pairs_created": len(created),
                "participants": len(employees),
                "closed_active_pairs": len(old_pairs),
                "unmatched": unmatched,
                "missing_personas": missing_personas,
                "same_department_pairs": same_department,
                "cross_site_pairs": cross_site,
                "recent_pairs": recent_pairs,
                "seed": int(SEED) if SEED else None,
                "format": FORMAT,
                "meeting_at": meeting_at.isoformat() if meeting_at else None,
                "pairs": created,
                "url": "https://creaton-dec.duckdns.org/coffee",
            }
            print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        await dispose_engine()
        from portal.redis_client import close_redis

        await close_redis()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except PairError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
PY
