#!/bin/sh
set -eu

mkdir -p /app/data/cohorts /app/results

if [ ! -f "${DB_PATH:-/app/data/trustchain.db}" ]; then
  echo "No audit log found; seeding cohorts and running a fast experiment..."
  python -m app.cli seed
  python -m app.cli experiment --fast --reset
else
  echo "Using existing audit log at ${DB_PATH}"
fi

exec python -m uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000
