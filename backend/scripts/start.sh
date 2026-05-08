#!/bin/bash
# Production start script for Railway (and any container deployment).
# Runs the custom migration runner first, then starts uvicorn.
# Uses exec so uvicorn is PID 1 and receives signals correctly.
set -e

echo "[start] Running database schema migrations..."
python -m app.migrations.cli migrate

echo "[start] Migrations complete. Starting API server on port ${PORT:-8000}..."
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8000}" \
    --workers "${UVICORN_WORKERS:-1}" \
    --log-level "${LOG_LEVEL:-info}" \
    --proxy-headers \
    --forwarded-allow-ips "*"
