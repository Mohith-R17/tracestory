#!/usr/bin/env bash
# Local Linux/WSL convenience launcher. Apply explicit development migrations first.
set -euo pipefail
cd "$(dirname "$0")"
if [[ -f .venv/bin/activate ]]; then
  source .venv/bin/activate
elif [[ -f venv/bin/activate ]]; then
  source venv/bin/activate
fi
pids=()
cleanup() {
  for pid in "${pids[@]}"; do
    kill "$pid" 2>/dev/null || true
  done
}
trap cleanup EXIT INT TERM
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 &
pids+=("$!")
python -m celery -A backend.workers.celery_app:celery_app worker -Q ingestion,enrichment --loglevel=info --concurrency=2 &
pids+=("$!")
python -m backend.messaging.dispatcher &
pids+=("$!")
(cd frontend && npm start) &
pids+=("$!")
echo "TraceStory API, worker, dispatcher and React started. Press Ctrl+C to stop these processes."
wait -n
