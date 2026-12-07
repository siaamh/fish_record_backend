# Fish Record – Wholesale Commission Trading Management

> কমিশন-ভিত্তিক পাইকারি ব্যবসা ব্যবস্থাপনা সিস্টেম (Bangladesh market)

## Stack

| Layer | Technology |
|---|---|
| Language | Python 3.12 |
| Framework | Django 5.x + Django REST Framework |
| Database | PostgreSQL 16 |
| Task queue | Celery 5 + Redis 7 |
| Auth | JWT (djangorestframework-simplejwt) |
| Container | Docker + Docker Compose |

---

## Quick Start (Development)

### 1. Prerequisites

- Docker Desktop (or Docker + Compose plugin)
- Python 3.12 (for local tooling)

### 2. Clone and configure

```bash
git clone <repo-url>
cd fish_record
cp .env.example .env
# Edit .env – set SECRET_KEY, DB_PASSWORD at minimum
```

### 3. Start services

```bash
docker compose up --build
```

The API is available at `http://localhost:8000/api/v1/`.
Swagger docs: `http://localhost:8000/api/docs/`.

### 4. Create a superuser

```bash
docker compose exec web python manage.py createsuperuser
```

---

## Development (without Docker)

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements/dev.txt
export DJANGO_SETTINGS_MODULE=fish_record.settings.dev
export SECRET_KEY=local-dev-key
export DB_PASSWORD=yourpassword
python manage.py migrate
python manage.py runserver
```

---

## Running Tests

```bash
# All tests with coverage
pytest

# Fast single run (no watch)
pytest --no-cov -x
```

---

## Linting

```bash
ruff check .          # lint
ruff format .         # format
mypy apps fish_record # type check
```

---

## Project Structure

```
fish_record/        – Django project package (settings, urls, celery, wsgi)
  settings/
    base.py         – shared settings
    dev.py          – development overrides
    prod.py         – production hardening
    test.py         – test overrides
apps/
  core/             – shared base models, pagination, permissions, exceptions
  accounts/         – custom User model, JWT auth
  tenants/          – Organization, Membership
  billing/          – Plan, Subscription, invoices, payment providers
  trading/          – Party, Product, Config, Sale, Payment
docker/             – Dockerfile, entrypoint
tests/              – pytest test suite
requirements/       – base.txt, dev.txt, prod.txt
scripts/            – backup, restore utilities
```

---

## Deployment

See `docker/Dockerfile` for the production image.  Set `DJANGO_SETTINGS_MODULE=fish_record.settings.prod`
and supply all env vars listed in `.env.example`.

### Gunicorn workers

The recommended formula is `workers = 2 * CPU_count + 1`.  For a 2-core server that is 5 workers.

---

## Database Backup & Restore

### Backup

```bash
bash scripts/backup_db.sh
# Creates an encrypted dump at backups/fish_record_YYYYMMDD_HHMMSS.sql.gz.enc
```

### Restore

```bash
bash scripts/restore_db.sh backups/fish_record_20260101_120000.sql.gz.enc
```

Backups are AES-256 encrypted.  Store the passphrase in a secrets manager, not in this repo.

---

## Environment Variables

See `.env.example` for a full list with descriptions.

---

## Contributing

1. Install pre-commit hooks: `pre-commit install`
2. All PRs must pass CI (lint + tests + migration check).
