#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "Checking Ollama on 127.0.0.1:11434..."
curl -sS --max-time 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1 \
  && echo "Ollama ready" \
  || echo "Ollama offline (Deterministic Rules fallback active)"

# Stop any prior local listeners cleanly (macOS & Linux portable)
for PORT in 8001 8002 3000; do
  PIDS="$(lsof -ti :"$PORT" 2>/dev/null || true)"
  if [ -n "$PIDS" ]; then
    kill $PIDS 2>/dev/null || true
    sleep 0.5
  fi
done
pkill -f "python -m worker.main" 2>/dev/null || true

# Start FastAPI primary node (:8001) on dual-stack/0.0.0.0
INSTANCE_ID=api-1 nohup uv run uvicorn api.main:app --host 0.0.0.0 --port 8001 </dev/null >/tmp/cha-bagan-api.log 2>&1 &
disown || true

# Start Outbox Worker in background when DATABASE_URL is set
if [ -n "${DATABASE_URL:-}" ]; then
  WORKER_ID=worker-1 nohup uv run python -m worker.main </dev/null >/tmp/cha-bagan-worker.log 2>&1 &
  disown || true
  echo "Outbox worker started (log: /tmp/cha-bagan-worker.log)"
fi

# Start Next.js UI (:3000) bound on dual-stack IPv6+IPv4 (::) so both localhost and 127.0.0.1 resolve cleanly
if [ -d "$ROOT_DIR/web/node_modules" ]; then
  cd "$ROOT_DIR/web"
  if [ ! -d "$ROOT_DIR/web/.next" ]; then
    npm run build >/tmp/cha-bagan-web-build.log 2>&1
  fi
  nohup npm run start -- -p 3000 -H :: </dev/null >/tmp/cha-bagan-web.log 2>&1 &
  disown || true
  cd "$ROOT_DIR"
fi

# Wait up to 10s for both API and Web UI to respond
for _ in $(seq 1 20); do
  if curl -sSf http://127.0.0.1:8001/health >/dev/null 2>&1 && curl -sSf http://localhost:3000 >/dev/null 2>&1; then
    echo "API ready    -> http://localhost:8001 (log: /tmp/cha-bagan-api.log)"
    echo "Web UI ready -> http://localhost:3000 (log: /tmp/cha-bagan-web.log)"
    exit 0
  fi
  sleep 0.5
done

echo "Warning: check /tmp/cha-bagan-api.log and /tmp/cha-bagan-web.log if startup is still warming up."
