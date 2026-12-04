#!/usr/bin/env bash
set -euo pipefail

for PORT in 8001 8002 3000; do
  PIDS="$(lsof -ti :"$PORT" 2>/dev/null || true)"
  if [ -n "$PIDS" ]; then
    kill $PIDS 2>/dev/null || true
    echo "Stopped process(es) on :$PORT ($PIDS)"
  fi
done
pkill -f "python -m worker.main" 2>/dev/null && echo "Stopped worker.main" || true
