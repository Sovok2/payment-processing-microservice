#!/bin/bash
set -e

echo "[api] Running Alembic migrations..."
alembic upgrade head

echo "[api] Starting uvicorn..."
exec uvicorn src.app.main:app --host 0.0.0.0 --port 8000
