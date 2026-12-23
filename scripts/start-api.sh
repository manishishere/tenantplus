#!/usr/bin/env bash
# Run migrations once in the parent process, before any Gunicorn workers start.
set -euo pipefail
cd "$(dirname "$0")/.."
export DEBUG=False
python manage.py migrate --noinput
python manage.py migrate --check
# Threaded workers handle I/O-bound API calls (DB, eSewa, SMTP) without
# multiplying memory; recycling bounds slow leaks. All values are overridable.
exec gunicorn --chdir backend tenantplus.wsgi:application \
  --bind "0.0.0.0:${PORT:-8000}" \
  --workers "${WEB_CONCURRENCY:-2}" \
  --worker-class gthread \
  --threads "${GUNICORN_THREADS:-4}" \
  --timeout "${GUNICORN_TIMEOUT:-60}" \
  --keep-alive 5 \
  --max-requests 1000 \
  --max-requests-jitter 100 \
  --access-logfile - --error-logfile -
