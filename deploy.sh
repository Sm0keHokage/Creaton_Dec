#!/usr/bin/env bash
# Запускается GitHub Actions после rsync в /srv/creaton_dec от пользователя deploy (группа docker).
# Поднимает весь стенд из docker-compose.yml в корне: фронтенд, бэкенд, ai-gateway.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
SITE_URL="https://creaton-dec.duckdns.org"
cd "$ROOT"

secret() { openssl rand -hex "${1:-32}"; }

# .env не хранится в репозитории: при первом запуске создаётся со случайными секретами
if [ ! -f .env ]; then
  umask 077
  cat > .env <<EOF
SITE_URL=$SITE_URL
PORTAL_DB_PASSWORD=$(secret 24)
SECRET_KEY=$(secret)
INTERNAL_API_KEY=$(secret)
AUTH_MODE=demo
COOKIE_SECURE=true
MODULE_RECOGNITION=true
MODULE_COFFEE=true
DEMO_SEED=true
SYNC_REFERENCE_DATA=true
RAG_MODE=gateway
AI_GATEWAY_API_KEY=$(secret)
AI_GATEWAY_PROVIDER=local_rag
GATEWAY_DB_PASSWORD=$(secret 24)
GATEWAY_ADMIN_PASSWORD=$(secret 12)
GATEWAY_ADMIN_SECRET_TOKEN=$(secret)
# Адрес Ollama; пусто - Ollama на этом сервере (host.docker.internal:11434)
LOCAL_RAG_BASE_URL=
EOF
  echo "created $ROOT/.env (пароль админки шлюза - GATEWAY_ADMIN_PASSWORD в этом файле)"
fi

# Раньше бэкенд поднимался отдельным проектом: останавливаем его, тома не трогаем
if [ -n "$(docker ps -aq --filter label=com.docker.compose.project=creaton-backend)" ]; then
  echo "stopping old compose project creaton-backend"
  docker compose -p creaton-backend -f app/backend-main/docker-compose.yml down --remove-orphans
fi

docker compose up -d --build --remove-orphans
docker image prune -f >/dev/null

wait_for() {
  local name="$1" url="$2"
  for _ in $(seq 1 60); do
    if curl -fsS "$url" >/dev/null 2>&1; then
      echo "$name is up"
      return 0
    fi
    sleep 2
  done
  echo "$name did not answer on $url" >&2
  return 1
}

failed=0
wait_for backend http://127.0.0.1:8000/health || failed=1
wait_for ai-gateway http://127.0.0.1:8100/docs || failed=1
wait_for frontend http://127.0.0.1:8080/healthz || failed=1
if [ "$failed" -ne 0 ]; then
  docker compose ps >&2
  docker compose logs --tail 60 backend-migrate backend ai-gateway gateway-prompt frontend >&2
  exit 1
fi
docker compose ps
