#!/usr/bin/env bash
# One-command local startup (Linux/macOS):  ./scripts/start.sh
# Installs dependencies on first run, then starts Task 1, Task 2, Task 3 and the frontend.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example. Add GEMINI_API_KEY or ANTHROPIC_API_KEY, then run again."
  exit 1
fi
mkdir -p data data/logs

if [ ! -d .venv ]; then python3 -m venv .venv; fi
# shellcheck disable=SC1091
. .venv/bin/activate
pip install -q -r backend/task1-knowledge-brain/requirements.txt -r backend/task3-meeting-to-scope/requirements.txt

( cd backend/task2-inbox-agent && [ -d node_modules ] || npm install --no-fund --no-audit )
( cd frontend && [ -d node_modules ] || npm install --no-fund --no-audit )

PIDS=()
cleanup() { echo "Stopping..."; for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null || true; done; }
trap cleanup EXIT INT TERM

( cd backend/task1-knowledge-brain && exec uvicorn app.main:app --host 0.0.0.0 --port 8001 ) > data/logs/task1.log 2>&1 & PIDS+=($!)
sleep 2
( cd backend/task2-inbox-agent && npm run build --silent && exec node dist/server.js ) > data/logs/task2.log 2>&1 & PIDS+=($!)
( cd backend/task3-meeting-to-scope && exec uvicorn app.main:app --host 0.0.0.0 --port 8003 ) > data/logs/task3.log 2>&1 & PIDS+=($!)
( cd frontend && exec npx vite --host 0.0.0.0 --port 5173 ) > data/logs/frontend.log 2>&1 & PIDS+=($!)

echo ""
echo "AI Tech Consultant is starting:"
echo "  Frontend        http://localhost:5173"
echo "  Knowledge Brain http://localhost:8001/docs"
echo "  Inbox Agent     http://localhost:8002/health"
echo "  Meeting->Scope  http://localhost:8003/docs"
echo "Logs: data/logs/*.log   (Ctrl+C stops everything)"
wait
