#!/usr/bin/env bash
# Docker entrypoint: wait for DB, run migrations, collect static, start server.
set -e

echo "⏳  Waiting for PostgreSQL..."
until pg_isready -h "${DB_HOST:-db}" -p "${DB_PORT:-5432}" -U "${DB_USER:-fish_record}"; do
  sleep 1
done
echo "✅  PostgreSQL is ready."

echo "🔄  Running migrations..."
python manage.py migrate --noinput

# echo "�  Seeding superuser..."
# python manage.py seed_superuser

echo "�📦  Collecting static files..."
python manage.py collectstatic --noinput

exec "$@"
