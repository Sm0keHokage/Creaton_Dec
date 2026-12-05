#!/usr/bin/env bash
# Создаёт кофе-пару для двух сотрудников на демо-стенде.
#
# Использование:
#   ./scripts/coffee-pair.sh                          # пара по умолчанию из переменных ниже
#   ./scripts/coffee-pair.sh novikova.a petrova.m     # любые два ad_login
#   MEETING=2026-12-10T15:00:00+05:00 ./scripts/coffee-pair.sh belova.o ivanov.p
#   FORMAT=onsite ./scripts/coffee-pair.sh petrova.m novikova.a
#
# MEETING — необязательное время встречи в ISO 8601 с часовым поясом.
# Без MEETING создаётся пара в статусе «Пара найдена»: участники сами предложат время.
# Скрипт сам включает участие в кофе-встречах и закрывает прежние активные пары этих людей.
set -euo pipefail

# Поменяйте здесь, если запускаете без аргументов
LOGIN_A="${1:-novikova.a}"
LOGIN_B="${2:-petrova.m}"

MEETING="${MEETING:-}"       # например: 2026-12-10T15:00:00+05:00
FORMAT="${FORMAT:-online}"   # online | onsite
SSH_TARGET="${SSH_TARGET:-root@185.20.225.245}"
STAND_DIR="${STAND_DIR:-/srv/creaton_dec}"

if [[ ! "$LOGIN_A" =~ ^[a-zA-Z0-9._-]+$ || ! "$LOGIN_B" =~ ^[a-zA-Z0-9._-]+$ ]]; then
  echo "Логины должны выглядеть как ad_login: буквы, цифры, точка, дефис" >&2
  exit 2
fi
if [ "$LOGIN_A" = "$LOGIN_B" ]; then
  echo "Нужны два разных сотрудника" >&2
  exit 2
fi
if [ "$FORMAT" != "online" ] && [ "$FORMAT" != "onsite" ]; then
  echo "FORMAT должен быть online или onsite" >&2
  exit 2
fi

remote_cmd="cd $(printf '%q' "$STAND_DIR") && docker compose exec -T \
  -e PAIR_A=$(printf '%q' "$LOGIN_A") \
  -e PAIR_B=$(printf '%q' "$LOGIN_B") \
  -e PAIR_MEETING=$(printf '%q' "$MEETING") \
  -e PAIR_FORMAT=$(printf '%q' "$FORMAT") \
  backend python -"

ssh "$SSH_TARGET" "$remote_cmd" <<'PY'
import asyncio
import json
import os
import sys
from datetime import UTC, datetime

from sqlalchemy import or_, select

from portal.clock import utcnow
from portal.db import dispose_engine, session_factory
from portal.models import ACTIVE_PAIR_STATUSES, CoffeePair, CoffeeProfile, Employee
from portal.services.notifications import notify, send_pending_push
from portal.services.recognition import blocked_message, department_map

LOGIN_A = os.environ["PAIR_A"].strip().lower()
LOGIN_B = os.environ["PAIR_B"].strip().lower()
MEETING = os.environ.get("PAIR_MEETING", "").strip()
FORMAT = os.environ.get("PAIR_FORMAT", "online").strip()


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


async def main() -> None:
    meeting_at = parse_meeting(MEETING)
    now = utcnow()
    try:
        async with session_factory()() as session:
            employees = (
                await session.scalars(
                    select(Employee).where(Employee.ad_login.in_([LOGIN_A, LOGIN_B]))
                )
            ).all()
            by_login = {employee.ad_login: employee for employee in employees}
            missing = [login for login in (LOGIN_A, LOGIN_B) if login not in by_login]
            if missing:
                raise PairError(f"Сотрудник не найден: {', '.join(missing)}")
            first, second = by_login[LOGIN_A], by_login[LOGIN_B]
            inactive = [employee.ad_login for employee in (first, second) if not employee.is_active]
            if inactive:
                raise PairError(f"Сотрудник неактивен: {', '.join(inactive)}")

            warnings: list[str] = []
            blocked = blocked_message(first, second, await department_map(session))
            if blocked:
                warnings.append(f"{blocked}: кнопка «Поблагодарить коллегу» после встречи будет недоступна")
            if FORMAT == "onsite":
                first_site = (first.site or "").strip().casefold()
                second_site = (second.site or "").strip().casefold()
                if first_site != second_site:
                    warnings.append(
                        f"для очной встречи разные площадки: {first.site or '—'} и {second.site or '—'}"
                    )

            # Участие включаем автоматически: иначе сотрудник увидит только экран «Участвовать»
            for employee in (first, second):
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

            # Вторая активная пара не нужна: в интерфейсе должна быть только новая
            old_pairs = (
                await session.scalars(
                    select(CoffeePair).where(
                        CoffeePair.status.in_(ACTIVE_PAIR_STATUSES),
                        or_(
                            CoffeePair.employee_a.in_([first.id, second.id]),
                            CoffeePair.employee_b.in_([first.id, second.id]),
                        ),
                    )
                )
            ).all()
            for pair in old_pairs:
                pair.status = "expired"
                pair.updated_at = now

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

            notifications = []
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
            await session.commit()
            await send_pending_push(session, notifications)

            result = {
                "pair_id": pair.id,
                "status": pair.status,
                "format": pair.format,
                "meeting_at": meeting_at.isoformat() if meeting_at else None,
                "participants": [
                    {"login": employee.ad_login, "fio": employee.fio} for employee in (first, second)
                ],
                "closed_active_pairs": len(old_pairs),
                "warnings": warnings,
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
