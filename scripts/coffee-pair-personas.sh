#!/usr/bin/env bash
# Создаёт кофе-пары только между тестовыми сотрудниками из data/demo/personas.json.
#
# Использование:
#   ./scripts/coffee-pair-personas.sh
#   SEED=42 ./scripts/coffee-pair-personas.sh
#   MEETING=2026-12-10T15:00:00+05:00 ./scripts/coffee-pair-personas.sh
#
# Это обёртка над coffee-pair-all.sh: остальные сотрудники не участвуют,
# прежние активные пары закрываются.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
export PERSONAS_ONLY=1
exec "$SCRIPT_DIR/coffee-pair-all.sh" "$@"
