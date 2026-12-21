#!/usr/bin/env bash
# Funciones compartidas por backup.sh y restore.sh (se carga con "source").
#
# Variables de entorno (todas opcionales):
#   TRACE_COMPOSE_FILE     archivo compose (por defecto compose.prod.yaml; para desarrollo: compose.yaml)
#   TRACE_ENV_FILE         archivo de entorno para --env-file (p. ej. .env.production)
#   TRACE_UPLOADS_PATH     ruta de las evidencias DENTRO del contenedor backend
#                          (prod: /var/lib/trace/uploads; desarrollo: /app/uploads)
#   MONGO_DB               base de MongoDB a respaldar (por defecto trace_events)
#   BACKUP_PASSPHRASE_FILE archivo con la frase de cifrado (openssl AES-256, PBKDF2); vacío = sin cifrar
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE_FILE="${TRACE_COMPOSE_FILE:-compose.prod.yaml}"
case "$COMPOSE_FILE" in /*) ;; *) COMPOSE_FILE="$ROOT/$COMPOSE_FILE" ;; esac
ENV_FILE="${TRACE_ENV_FILE:-}"
UPLOADS_PATH="${TRACE_UPLOADS_PATH:-/var/lib/trace/uploads}"
MONGO_DB_NAME="${MONGO_DB:-trace_events}"
PASSPHRASE_FILE="${BACKUP_PASSPHRASE_FILE:-}"

log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" >&2; }
die() { log "ERROR: $*"; exit 1; }

dc() {
  if [ -n "$ENV_FILE" ]; then
    docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" "$@"
  else
    docker compose -f "$COMPOSE_FILE" "$@"
  fi
}

# Cifra stdin -> stdout si hay frase; si no, cat.
maybe_encrypt() {
  if [ -n "$PASSPHRASE_FILE" ]; then
    openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass "file:$PASSPHRASE_FILE"
  else
    cat
  fi
}
# Descifra el archivo $1 a stdout (según su extensión .enc).
read_backup_file() {
  case "$1" in
    *.enc)
      [ -n "$PASSPHRASE_FILE" ] || die "$1 está cifrado: defina BACKUP_PASSPHRASE_FILE."
      openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass "file:$PASSPHRASE_FILE" -in "$1" ;;
    *) cat "$1" ;;
  esac
}

# Comandos dentro de los contenedores (credenciales leídas del entorno del propio contenedor).
pg_sql() { # pg_sql DB "SQL"  -> stdout sin formato
  dc exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$1" -Atq -v ON_ERROR_STOP=1 -c "$2"' sh "$1" "$2"
}
mongo_eval() { # mongo_eval "JS"
  dc exec -T mongo sh -c 'mongosh --quiet -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin --eval "$1"' sh "$1"
}
