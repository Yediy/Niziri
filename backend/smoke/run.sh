#!/bin/sh
set -eu
PG_BIN=$(find /usr/lib/postgresql -name initdb -printf '%h\n' | head -1)
test -n "$PG_BIN"
WORK=$(mktemp -d)
trap '"$PG_BIN/pg_ctl" -D "$WORK/data" -m immediate stop >/dev/null 2>&1 || true' EXIT
"$PG_BIN/initdb" -D "$WORK/data" -U postgres -A trust >/dev/null
"$PG_BIN/pg_ctl" -D "$WORK/data" -o "-h 127.0.0.1 -k $WORK -p 5432" -w start >/dev/null
"$PG_BIN/createdb" -h 127.0.0.1 -U postgres skincare_test
export DATABASE_URL=postgresql://postgres@127.0.0.1:5432/skincare_test
export PYTHONPATH=/app
export JWT_SECRET=test-only-no-production-auth-0123456789abcdef
export PASSWORD_RESET_EMAIL_DELIVERY_KEY=test-only-no-production-reset-9876543210abcdef
export ENVIRONMENT=staging
export REDIS_URL=redis://127.0.0.1:6379/1
timeout --kill-after=10s 240s python /app/smoke/railway_lifecycle.py
