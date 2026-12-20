#!/usr/bin/env bash
# Spatial BIM Fabrication - dev launcher (macOS / Linux). Starts API :8000 and web app :5173.
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd)"
cd "$root/backend"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --quiet -e "."
if [ ! -f .env ]; then
  cp .env.example .env
  key=$(python3 -c 'import secrets;print(secrets.token_hex(32))')
  sed -i.bak "s/change-me-to-a-long-random-string/$key/" .env && rm -f .env.bak
fi
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 &
api_pid=$!
cd "$root/frontend"
[ -d node_modules ] || npm install --no-audit --no-fund
npm run dev &
web_pid=$!
trap 'kill $api_pid $web_pid 2>/dev/null' EXIT
for _ in $(seq 1 40); do curl -sf http://127.0.0.1:8000/api/health >/dev/null && break; sleep 1; done
sleep 2
( command -v open >/dev/null && open http://localhost:5173 ) || ( command -v xdg-open >/dev/null && xdg-open http://localhost:5173 ) || true
echo "Spatial BIM Fabrication: http://localhost:5173  (API docs http://127.0.0.1:8000/docs)  login admin@spatialbim.com / admin"
wait
