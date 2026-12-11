#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -f frontend/dist/index.html ] && [ -d frontend ]; then
  (cd frontend && npm install && npm run build)
fi
exec .venv/bin/uvicorn app.main:app --host "${HOST:-127.0.0.1}" --port "${PORT:-8080}" --reload
