#!/bin/bash
# Production start script — runs inside the backend container.
# Executes migrations, forks the RQ worker, then starts uvicorn.
set -e

echo "[start] Running database schema migrations..."
python -m app.migrations.cli migrate

echo "[start] Starting RQ worker in background..."
python -m app.workers.run_worker &

echo "[start] Starting API server on port ${PORT:-8000}..."
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8000}" \
    --workers "${UVICORN_WORKERS:-1}" \
    --log-level "${LOG_LEVEL:-info}" \
    --proxy-headers \
    --forwarded-allow-ips "*"
