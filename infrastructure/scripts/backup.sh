#!/usr/bin/env bash
# Backup de TRACE: PostgreSQL (pg_dump -Fc), MongoDB (mongodump) y evidencias subidas.
#
#   infrastructure/scripts/backup.sh
#
# Genera  $BACKUP_DIR/trace-<UTC>/{postgres.dump,mongo.archive.gz,uploads.tar.gz,manifest.env,SHA256SUMS}
# (con sufijo .enc si BACKUP_PASSPHRASE_FILE está definido), verifica la integridad y, salvo
# BACKUP_VERIFY=0, restaura en una base TEMPORAL para comprobar que el backup se puede restaurar.
# Variables: ver _common.sh. Propias: BACKUP_DIR (./backups), BACKUP_RETENTION_DAYS (14), BACKUP_VERIFY (1).
# Programar con cron, p. ej.:  15 2 * * * cd /opt/trace && infrastructure/scripts/backup.sh >> /var/log/trace-backup.log 2>&1
set -euo pipefail
# shellcheck source=_common.sh
source "$(dirname "${BASH_SOURCE[0]}")/_common.sh"

BACKUP_DIR="${BACKUP_DIR:-$ROOT/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
umask 077

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
dest="$BACKUP_DIR/trace-$stamp"
mkdir -p "$dest"
ext=""; [ -n "$PASSPHRASE_FILE" ] && ext=".enc"
trap 'rc=$?; if [ $rc -ne 0 ]; then log "Backup FALLIDO; se elimina el directorio parcial $dest"; rm -rf "$dest"; fi' EXIT

log "PostgreSQL: pg_dump -Fc"
dc exec -T postgres sh -c 'pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' | maybe_encrypt > "$dest/postgres.dump$ext"

log "MongoDB: mongodump ($MONGO_DB_NAME)"
dc exec -T mongo sh -c 'mongodump --quiet --archive --gzip -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin --db "$1"' sh "$MONGO_DB_NAME" \
  | maybe_encrypt > "$dest/mongo.archive.gz$ext"

if dc exec -T backend test -d "$UPLOADS_PATH" 2>/dev/null; then
  log "Evidencias: tar de $UPLOADS_PATH"
  dc exec -T backend tar -czf - -C "$UPLOADS_PATH" . | maybe_encrypt > "$dest/uploads.tar.gz$ext"
else
  log "AVISO: $UPLOADS_PATH no existe en el contenedor backend; evidencias NO respaldadas."
fi

# --- Manifiesto (datos para verificar la restauración) ---
db_name="$(dc exec -T postgres sh -c 'printf %s "$POSTGRES_DB"')"
{
  echo "created_utc=$stamp"
  echo "pg_database=$db_name"
  echo "pg_tables=$(pg_sql "$db_name" "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")"
  echo "alembic_revision=$(pg_sql "$db_name" 'SELECT version_num FROM alembic_version')"
  echo "users_rows=$(pg_sql "$db_name" 'SELECT count(*) FROM users')"
  echo "audit_rows=$(pg_sql "$db_name" 'SELECT count(*) FROM audit_log')"
  echo "mongo_db=$MONGO_DB_NAME"
  echo "mongo_collections=$(mongo_eval "db.getSiblingDB('$MONGO_DB_NAME').getCollectionNames().length" | tail -n1)"
  echo "encrypted=$([ -n "$PASSPHRASE_FILE" ] && echo yes || echo no)"
} > "$dest/manifest.env"

# --- Integridad ---
log "Verificando integridad de los archivos"
# pg_restore -l no lee todo el archivo: el cat anterior puede recibir SIGPIPE, por eso solo se mira el
# estado de pg_restore.
set +o pipefail
read_backup_file "$dest/postgres.dump$ext" | dc exec -T postgres pg_restore -l > /dev/null
pg_list_rc=${PIPESTATUS[1]}
set -o pipefail
[ "$pg_list_rc" = 0 ] || die "pg_restore -l falló: dump corrupto."
read_backup_file "$dest/mongo.archive.gz$ext" | gzip -t || die "mongo.archive.gz corrupto."
[ ! -f "$dest/uploads.tar.gz$ext" ] || read_backup_file "$dest/uploads.tar.gz$ext" | tar -tzf - > /dev/null || die "uploads.tar.gz corrupto."
( cd "$dest" && sha256sum -- * | grep -v ' SHA256SUMS$' > SHA256SUMS )
log "SHA256SUMS escrito"

if [ "${BACKUP_VERIFY:-1}" != "0" ]; then
  "$(dirname "${BASH_SOURCE[0]}")/restore.sh" --verify-only "$dest"
fi

# --- Retención ---
log "Retención: se eliminan backups con más de $RETENTION_DAYS días"
find "$BACKUP_DIR" -maxdepth 1 -type d -name 'trace-20*' -mtime +"$RETENTION_DAYS" ! -path "$dest" -print -exec rm -rf {} +

trap - EXIT
log "Backup OK: $dest"
echo "$dest"
