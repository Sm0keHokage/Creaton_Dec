#!/usr/bin/env bash
# Запускается GitHub Actions (deploy-dev.yml) после rsync в /srv/creaton_dec от пользователя deploy.
# Поднимает бэкенд портала (app/backend-main). Пользователь deploy должен быть в группе docker.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
BACKEND="$ROOT/app/backend-main"
PROJECT="creaton-backend"
SITE_URL="https://creaton-dec.duckdns.org"

cd "$BACKEND"

# .env не хранится в репозитории: при первом запуске создаётся со случайными секретами
if [ ! -f .env ]; then
  umask 077
  cat > .env <<EOF
POSTGRES_USER=portal
POSTGRES_PASSWORD=$(openssl rand -hex 24)
POSTGRES_DB=portal
SECRET_KEY=$(openssl rand -hex 32)
INTERNAL_API_KEY=$(openssl rand -hex 32)
AUTH_MODE=demo
COOKIE_SECURE=true
CORS_ORIGINS=$SITE_URL
PUBLIC_BASE_URL=$SITE_URL
API_PORT=8000
ITILIUM_MODE=stub
RAG_MODE=stub
ORG_SOURCE=csv
MODULE_RECOGNITION=true
MODULE_COFFEE=true
DEMO_SEED=true
INSTALL_DEV=false
LOG_JSON=true
LOG_LEVEL=INFO
EOF
  echo "created $BACKEND/.env"
fi

docker compose -p "$PROJECT" up -d --build --remove-orphans
docker image prune -f >/dev/null

# Ждём, пока api ответит (миграции идут в migrate до старта api)
for _ in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1; then
    echo "backend is up"
    exit 0
  fi
  sleep 2
done
echo "backend did not answer on /health" >&2
docker compose -p "$PROJECT" logs --tail 50 migrate api >&2
exit 1
