#!/usr/bin/env sh
# Nightly encrypted PostgreSQL backup script for Black Box.
# Run via host cron or a scheduled container with BACKUP_PASSPHRASE set.
set -eu

STAMP="$(date -u +%Y-%m-%dT%H%M%SZ)"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/blackbox}"
OUT_FILE="${BACKUP_DIR}/blackbox-${STAMP}.sql.gz.enc"
mkdir -p "${BACKUP_DIR}"

if ! pg_dump "${DATABASE_URL:?DATABASE_URL required}" \
  | gzip -9 \
  | openssl enc -aes-256-cbc -pbkdf2 -salt -pass env:BACKUP_PASSPHRASE -out "${OUT_FILE}"; then
  echo "Backup failed at ${STAMP}" >&2
  python manage.py log_system_event "Nightly encrypted backup failed at ${STAMP}" || true
  exit 1
fi

# Optional off-host copy (configure RCLONE_REMOTE e.g. s3:blackbox-backups)
if [ -n "${RCLONE_REMOTE:-}" ]; then
  rclone copy "${OUT_FILE}" "${RCLONE_REMOTE}" || {
    python manage.py log_system_event "Off-host backup upload failed at ${STAMP}" || true
    exit 1
  }
fi

# Keep last 30 local encrypted snapshots
find "${BACKUP_DIR}" -name "blackbox-*.sql.gz.enc" -mtime +30 -delete
echo "Backup completed: ${OUT_FILE}"
