#!/usr/bin/env bash
# Daily encrypted PostgreSQL backup.
# Usage: bash scripts/backup_db.sh
# Requires: pg_dump, openssl, BACKUP_PASSPHRASE env var

set -euo pipefail

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_DIR="${BACKUP_DIR:-backups}"
BACKUP_FILE="${BACKUP_DIR}/fish_record_${TIMESTAMP}.sql.gz.enc"

mkdir -p "${BACKUP_DIR}"

echo "📦  Backing up database..."
PGPASSWORD="${DB_PASSWORD:?}" pg_dump \
    -h "${DB_HOST:-db}" \
    -p "${DB_PORT:-5432}" \
    -U "${DB_USER:-fish_record}" \
    "${DB_NAME:-fish_record}" \
  | gzip \
  | openssl enc -aes-256-cbc -pbkdf2 -pass pass:"${BACKUP_PASSPHRASE:?}" \
  > "${BACKUP_FILE}"

echo "✅  Backup saved to ${BACKUP_FILE}"

# Keep only the last 30 backups
find "${BACKUP_DIR}" -name "fish_record_*.sql.gz.enc" -mtime +30 -delete
echo "🧹  Old backups pruned."
