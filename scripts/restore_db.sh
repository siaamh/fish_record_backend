#!/usr/bin/env bash
# Restore a database backup created by backup_db.sh
# Usage: bash scripts/restore_db.sh <backup_file>
# Requires: psql, openssl, BACKUP_PASSPHRASE env var

set -euo pipefail

BACKUP_FILE="${1:?Usage: restore_db.sh <backup_file>}"

echo "⚠️   This will OVERWRITE the current database '${DB_NAME:-fish_record}'."
read -p "Type 'yes' to confirm: " CONFIRM
if [[ "${CONFIRM}" != "yes" ]]; then
  echo "Aborted."
  exit 1
fi

echo "🔄  Restoring from ${BACKUP_FILE}..."
openssl enc -d -aes-256-cbc -pbkdf2 -pass pass:"${BACKUP_PASSPHRASE:?}" \
  -in "${BACKUP_FILE}" \
  | gunzip \
  | PGPASSWORD="${DB_PASSWORD:?}" psql \
      -h "${DB_HOST:-db}" \
      -p "${DB_PORT:-5432}" \
      -U "${DB_USER:-fish_record}" \
      "${DB_NAME:-fish_record}"

echo "✅  Restore complete."
