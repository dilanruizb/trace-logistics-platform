#!/usr/bin/env bash
# Restauración de TRACE desde un backup de backup.sh.
#
#   restore.sh --verify-only  <dir>   restaura en bases TEMPORALES, compara con el manifiesto y las borra
#   restore.sh --target-db X  <dir>   restaura PostgreSQL en la base X (se crea; no toca la base viva)
#   restore.sh --yes          <dir>   RESTAURACIÓN REAL sobre la base viva (DESTRUCTIVA): detiene
#                                     backend/worker/frontend, reemplaza PostgreSQL, MongoDB y evidencias
# Opciones: --no-uploads. Variables: ver _common.sh (BACKUP_PASSPHRASE_FILE si el backup está cifrado).
set -euo pipefail
# shellcheck source=_common.sh
source "$(dirname "${BASH_SOURCE[0]}")/_common.sh"

mode=""; target_db=""; skip_uploads=0; dir=""
while [ $# -gt 0 ]; do
  case "$1" in
    --verify-only) mode=verify ;;
    --yes) mode=live ;;
    --target-db) mode=target; target_db="${2:?--target-db requiere un nombre}"; shift ;;
    --no-uploads) skip_uploads=1 ;;
    -h|--help) sed -n 2,9p "$0"; exit 0 ;;
    -*) die "opción desconocida: $1" ;;
    *) dir="$1" ;;
  esac
  shift
done
[ -n "$mode" ] || die "indique --verify-only, --target-db NOMBRE o --yes (ver --help)."
[ -d "$dir" ] || die "directorio de backup inexistente: ${dir:-<vacío>}"
# shellcheck disable=SC1091
source "$dir/manifest.env"
ext=""; [ "$encrypted" = "yes" ] && ext=".enc"

log "Verificando SHA256SUMS"
( cd "$dir" && sha256sum -c --quiet SHA256SUMS ) || die "checksums no coinciden: backup alterado o corrupto."

stamp="$(date -u +%Y%m%d%H%M%S)"
case "$mode" in
  verify) pg_target="trace_verify_$stamp"; mongo_target="trace_verify_$stamp" ;;
  target) pg_target="$target_db"; mongo_target="" ;;
  live)   pg_target="$pg_database"; mongo_target="$mongo_db" ;;
esac
case "$pg_target" in *[!A-Za-z0-9_]*) die "nombre de base inválido: $pg_target" ;; esac

cleanup() {
  if [ "$mode" = verify ]; then
    pg_sql postgres "DROP DATABASE IF EXISTS $pg_target WITH (FORCE)" >/dev/null 2>&1 || true
    mongo_eval "db.getSiblingDB('$mongo_target').dropDatabase()" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

if [ "$mode" = live ]; then
  log "Deteniendo backend, worker y frontend"
  dc stop frontend worker backend >/dev/null 2>&1 || true
  pg_sql postgres "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='$pg_target' AND pid <> pg_backend_pid()" >/dev/null
  pg_sql postgres "DROP DATABASE IF EXISTS $pg_target"
fi

# Base viva: se recrea con el dueño original (trace_owner en prod); temporal/destino: dueño = admin.
if [ "$mode" = live ] && pg_sql postgres "SELECT 1 FROM pg_roles WHERE rolname='trace_owner'" | grep -q 1; then
  pg_sql postgres "CREATE DATABASE $pg_target OWNER trace_owner"
else
  pg_sql postgres "CREATE DATABASE $pg_target"
fi

log "PostgreSQL: pg_restore en $pg_target"
restore_flags=(--exit-on-error)
[ "$mode" != live ] && restore_flags+=(--no-owner --no-privileges)
read_backup_file "$dir/postgres.dump$ext" \
  | dc exec -T postgres sh -c 'db="$1"; shift; pg_restore -U "$POSTGRES_USER" -d "$db" "$@"' sh "$pg_target" "${restore_flags[@]}"

if [ "$mode" = verify ] || [ "$mode" = live ]; then
  log "MongoDB: mongorestore en $mongo_target"
  read_backup_file "$dir/mongo.archive.gz$ext" \
    | dc exec -T mongo sh -c 'mongorestore --quiet --archive --gzip --drop -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin --nsInclude "$1.*" --nsFrom "$1.*" --nsTo "$2.*"' sh "$mongo_db" "$mongo_target"
fi

# --- Comparación con el manifiesto ---
fail=0
check() { # check NOMBRE ESPERADO OBTENIDO [estricto]
  if [ "$2" = "$3" ]; then log "OK    $1 = $3"
  elif [ "${4:-strict}" = strict ]; then log "FALLA $1: esperado $2, obtenido $3"; fail=1
  else log "AVISO $1: manifiesto $2, restaurado $3 (la base viva pudo cambiar entre el manifiesto y el dump)"; fi
}
check pg_tables "$pg_tables" "$(pg_sql "$pg_target" "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")"
check alembic_revision "$alembic_revision" "$(pg_sql "$pg_target" 'SELECT version_num FROM alembic_version')"
check users_rows "$users_rows" "$(pg_sql "$pg_target" 'SELECT count(*) FROM users')" soft
check audit_rows "$audit_rows" "$(pg_sql "$pg_target" 'SELECT count(*) FROM audit_log')" soft
if [ -n "$mongo_target" ]; then
  check mongo_collections "$mongo_collections" "$(mongo_eval "db.getSiblingDB('$mongo_target').getCollectionNames().length" | tail -n1)"
fi

if [ "$mode" = live ] && [ "$skip_uploads" = 0 ] && [ -f "$dir/uploads.tar.gz$ext" ]; then
  log "Evidencias: se restauran en $UPLOADS_PATH (volumen del backend)"
  read_backup_file "$dir/uploads.tar.gz$ext" \
    | dc run --rm -T --no-deps --entrypoint sh backend -c "tar -xzf - -C '$UPLOADS_PATH'"
fi

[ "$fail" = 0 ] || die "la verificación de la restauración FALLÓ."
if [ "$mode" = live ]; then
  if dc config --services | grep -qx db-grants; then
    log "Reaplicando privilegios de trace_app"; dc run --rm db-grants
  fi
  log "Restauración real completa. Inicie la pila:  docker compose -f $COMPOSE_FILE up -d"
elif [ "$mode" = verify ]; then
  log "Verificación OK: el backup se restauró correctamente en una base temporal (ya eliminada)."
else
  log "Restaurado en la base '$pg_target' (no se tocó la base viva)."
fi
