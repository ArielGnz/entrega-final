#!/usr/bin/env bash
# Un solo comando para levantar todo:  ./run.sh
#  - Con Docker: API + Redis + Phoenix (docker compose)
#  - Sin Docker: venv local + API (Phoenix opcional: PHOENIX_COLLECTOR_ENDPOINT en .env)
set -euo pipefail
cd "$(dirname "$0")"

[ -f .env ] || { cp .env.example .env; echo ">> Creé .env desde .env.example: completá OPENAI_API_KEY y volvé a ejecutar."; exit 1; }
grep -qE '^OPENAI_API_KEY=.+' .env || { echo ">> Falta OPENAI_API_KEY en .env"; exit 1; }

if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
  exec docker compose up --build
fi

PY=$(command -v python3.12 || command -v python3 || command -v python)
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3,12) else 1)' || { echo ">> Se requiere Python 3.12+"; exit 1; }
[ -d .venv ] || "$PY" -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate 2>/dev/null || source .venv/Scripts/activate
pip install -q -e .
echo ">> API en http://localhost:8000/docs"
exec uvicorn intelligence.api.main:app --host 0.0.0.0 --port 8000
