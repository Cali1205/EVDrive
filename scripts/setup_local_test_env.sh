#!/usr/bin/env bash
set -euo pipefail

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt

python - <<'PY'
from app import database

database.create_tables()
print('Created/verified database tables in ev_drives.db')
PY

python scripts/seed_demo_data.py

echo
echo "Local test environment is ready."
echo "Run tests:        source .venv/bin/activate && pytest -q"
echo "Run frontend app: source .venv/bin/activate && python frontend_app.py"
