#!/usr/bin/env bash
# One-command local demo: infra, migrations, simulated history, API, frontend
# and (if weights are configured) the detection worker. Ctrl-C stops all of it.
#   make demo            # or: scripts/demo.sh
# Ports can be overridden: API_PORT=8010 WEB_PORT=5173
set -euo pipefail
cd "$(dirname "$0")/.."

API_PORT="${API_PORT:-8010}"
WEB_PORT="${WEB_PORT:-5173}"
PY=.venv/bin/python
[ -x "$PY" ] || { echo "no .venv: run  python3 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt"; exit 1; }
[ -d frontend/node_modules ] || npm --prefix frontend install --silent

for port in "$API_PORT" "$WEB_PORT"; do
  if lsof -ti ":$port" >/dev/null 2>&1; then
    echo "port $port is already in use; free it or set API_PORT / WEB_PORT"; exit 1
  fi
done

# Another project may already hold 5432; then RoadTwin's database uses 5433.
if lsof -ti :5432 >/dev/null 2>&1 && ! docker port roadtwin-postgres 5432 2>/dev/null | grep -q ':5432$'; then
  export POSTGRES_PORT=5433
  echo "   port 5432 is taken by another service; RoadTwin's database uses $POSTGRES_PORT"
fi
# The demo has its own database, so running the test suite (which clears
# tables) can never wipe the simulated history.
DB_PORT="${POSTGRES_PORT:-5432}"
DB_AUTH="roadtwin:${POSTGRES_PASSWORD:-roadtwin_dev}@localhost:$DB_PORT/roadtwin_demo"
export DATABASE_URL="postgresql+asyncpg://$DB_AUTH"
export DATABASE_URL_SYNC="postgresql+psycopg://$DB_AUTH"

echo "-> services (Postgres, Redis, MinIO)"
docker compose up -d postgres redis minio >/dev/null
for _ in $(seq 1 30); do
  docker compose exec -T postgres pg_isready -U "${POSTGRES_USER:-roadtwin}" >/dev/null 2>&1 && break
  sleep 1
done

docker compose exec -T postgres psql -U roadtwin -d roadtwin -tAc "SELECT 1 FROM pg_database WHERE datname='roadtwin_demo'" | grep -q 1 \
  || docker compose exec -T postgres psql -U roadtwin -d roadtwin -c "CREATE DATABASE roadtwin_demo" >/dev/null

echo "-> database migrations"
.venv/bin/alembic -c backend/alembic.ini upgrade head >/dev/null

echo "-> simulated city history (about 20 s)"
$PY -m backend.scripts.seed_demo

pids=()
cleanup() { echo; echo "stopping..."; kill "${pids[@]}" 2>/dev/null || true; wait 2>/dev/null || true; }
trap cleanup EXIT INT TERM

.venv/bin/uvicorn backend.main:app --port "$API_PORT" >/tmp/roadtwin-api.log 2>&1 & pids+=($!)
ROADTWIN_API="http://localhost:$API_PORT" npm --prefix frontend run dev -- --port "$WEB_PORT" --strictPort >/tmp/roadtwin-web.log 2>&1 & pids+=($!)

if $PY -c "from backend.core.config import settings as s; import os,sys; sys.exit(0 if s.yolo_weights_path and os.path.exists(s.yolo_weights_path) else 1)"; then
  .venv/bin/arq backend.worker.WorkerSettings >/tmp/roadtwin-worker.log 2>&1 & pids+=($!)
  worker="running (live photo uploads are analysed)"
else
  worker="off (no YOLO weights configured; uploads stay 'pending')"
fi

cat <<MSG

RoadTwin demo is up
  Citizen report   http://localhost:$WEB_PORT/#/report
  Public map       http://localhost:$WEB_PORT/#/map
  Authority        http://localhost:$WEB_PORT/#/authority   (demo@roadtwin.local / roadtwin-demo-2026)
  API docs         http://localhost:$API_PORT/docs
  Detection worker $worker
All road history here is simulated. Logs: /tmp/roadtwin-{api,web,worker}.log   Ctrl-C to stop.
MSG
wait
