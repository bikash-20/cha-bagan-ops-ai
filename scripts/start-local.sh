#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "Checking Ollama on 127.0.0.1:11434..."
curl -sS http://127.0.0.1:11434/api/tags >/dev/null && echo "Ollama ready" || echo "Ollama offline (Rules fallback active)"

# Stop any prior local dev listeners cleanly
lsof -ti :8001 | xargs -r kill 2>/dev/null || true
lsof -ti :3000 | xargs -r kill 2>/dev/null || true

nohup uv run uvicorn api.main:app --host 127.0.0.1 --port 8001 >/tmp/cha-bagan-api.log 2>&1 &
echo "API started on http://127.0.0.1:8001 (log: /tmp/cha-bagan-api.log)"

if [ -d "$ROOT_DIR/web/node_modules" ]; then
  cd "$ROOT_DIR/web"
  nohup npm run dev -- -p 3000 -H 127.0.0.1 >/tmp/cha-bagan-web.log 2>&1 &
  echo "Web UI started on http://127.0.0.1:3000 (log: /tmp/cha-bagan-web.log)"
fi
