#!/usr/bin/env sh
# Bootstraps and runs the entire Black Box application (backend, frontend UI, PWA, and demo data).
# Usage: ./run.sh [--postgres] [--reseed] [--port 8000]
set -eu

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
cd "${SCRIPT_DIR}"

PORT="${PORT:-8000}"
HOST_ADDR="${HOST_ADDR:-127.0.0.1}"
USE_POSTGRES=0
RESEED=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --postgres) USE_POSTGRES=1 ;;
    --reseed) RESEED=1 ;;
    --port) PORT="$2"; shift ;;
    --host) HOST_ADDR="$2"; shift ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
  shift
done

if [ -x ".venv/bin/python" ]; then
  VENV_PY=".venv/bin/python"
elif [ -x ".venv/Scripts/python.exe" ]; then
  VENV_PY=".venv/Scripts/python.exe"
else
  echo "[1/5] Creating virtual environment and installing dependencies..."
  if command -v uv >/dev/null 2>&1; then
    uv venv .venv
    if [ -x ".venv/bin/python" ]; then VENV_PY=".venv/bin/python"; else VENV_PY=".venv/Scripts/python.exe"; fi
    uv pip install --python "${VENV_PY}" -e ".[dev]"
  else
    python3 -m venv .venv
    if [ -x ".venv/bin/python" ]; then VENV_PY=".venv/bin/python"; else VENV_PY=".venv/Scripts/python.exe"; fi
    "${VENV_PY}" -m pip install --upgrade pip
    "${VENV_PY}" -m pip install -e ".[dev]"
  fi
fi

if [ ! -f ".env" ] && [ -f ".env.example" ]; then
  cp ".env.example" ".env"
  echo "[2/5] Created .env from .env.example."
fi

if [ "${USE_POSTGRES}" -eq 1 ]; then
  echo "[3/5] Starting PostgreSQL container via Docker Compose..."
  docker compose -f docker/compose.yml up -d db
  export DATABASE_URL="${DATABASE_URL:-postgres://blackbox:blackbox@localhost:5432/blackbox}"
fi

echo "[4/5] Applying database migrations..."
"${VENV_PY}" manage.py migrate --noinput

HAS_DEMO=$("${VENV_PY}" -c "
import os, django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.local')
django.setup()
from apps.accounts.models import User
from apps.recorder.models import Event
u = User.objects.filter(username='demo').first()
print('yes' if (u and Event.objects.filter(user=u).exists()) else 'no')
")

if [ "${RESEED}" -eq 1 ] || [ "${HAS_DEMO}" != "yes" ]; then
  echo "[5/5] Seeding 90-day planted demo dataset..."
  "${VENV_PY}" manage.py reset_demo
fi

echo ""
echo "Black Box is starting at http://${HOST_ADDR}:${PORT}/"
echo "  - Click 'Try the demo' on the login page to explore 90 days of planted data immediately."
echo ""

exec "${VENV_PY}" manage.py runserver "${HOST_ADDR}:${PORT}"
