#!/bin/sh
# Prepare the database, then hand over to the container command.
set -e

if [ "${CORNERWATCH_MIGRATE:-1}" = "1" ]; then
  attempt=1
  until python manage.py migrate --noinput; do
    if [ "$attempt" -ge 10 ]; then
      echo "Database is not reachable after $attempt attempts." >&2
      exit 1
    fi
    echo "Waiting for the database (attempt $attempt)..." >&2
    attempt=$((attempt + 1))
    sleep 3
  done
fi

if [ "${CORNERWATCH_DEMO:-0}" = "1" ]; then
  python manage.py load_demo --password "${CORNERWATCH_DEMO_PASSWORD:-cornerwatch-demo}"
fi

exec "$@"
