#!/usr/bin/env bash
# Render build command, run from the repository root.
set -euo pipefail
cd "$(dirname "$0")"
export DEBUG=False
python -m pip install -r requirements.txt
python -m pip check
python manage.py check --deploy --fail-level ERROR
python manage.py collectstatic --noinput
