#!/usr/bin/env bash
# Despliegue en el servidor (lo ejecuta el workflow deploy.yml por SSH, o un operador a mano).
#   TRACE_TAG=<sha|tag> infrastructure/scripts/deploy.sh
# Pasos: backup previo con verificación -> pull de imágenes -> migrate (+db-grants) -> up -> health.
# Guarda la etiqueta anterior en .deploy-previous-tag para el rollback (ver docs/operacion.md).
# Requiere en el directorio del repo en el servidor: compose.prod.yaml, .env.production (no versionado).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."

: "${TRACE_TAG:?definir TRACE_TAG (etiqueta de imagen a desplegar)}"
ENV_FILE="${TRACE_ENV_FILE:-.env.production}"
[ -f "$ENV_FILE" ] || { echo "Falta $ENV_FILE" >&2; exit 1; }
dc() { docker compose -f compose.prod.yaml --env-file "$ENV_FILE" "$@"; }

previous="$(grep -E '^TRACE_TAG=' "$ENV_FILE" | cut -d= -f2- || true)"
echo "Etiqueta actual: ${previous:-<ninguna>}  ->  nueva: $TRACE_TAG"

if dc ps --status running --services 2>/dev/null | grep -qx postgres; then
  echo "== Backup previo"
  TRACE_COMPOSE_FILE=compose.prod.yaml TRACE_ENV_FILE="$ENV_FILE" infrastructure/scripts/backup.sh
else
  echo "== Primer despliegue: no hay base de datos que respaldar"
fi

export TRACE_TAG
echo "== Descargando imágenes"
if [ "${TRACE_SKIP_PULL:-0}" = "1" ]; then echo "(TRACE_SKIP_PULL=1: se usan las imágenes locales)"; else dc pull backend frontend; fi
echo "== Migraciones y privilegios (migrate -> db-grants, con el rol dueño)"
dc run --rm db-grants
echo "== Levantando la pila"
dc up -d --no-build --wait --wait-timeout 300
echo "== Salud"
port="$(grep -E '^FRONTEND_PORT=' "$ENV_FILE" | cut -d= -f2- || true)"; port="${port:-8080}"
curl -fsS "http://127.0.0.1:${port}/api/v1/health"; echo

# Registrar la etiqueta desplegada y la anterior (solo si el despliegue fue sano).
[ -z "$previous" ] || echo "$previous" > .deploy-previous-tag
if grep -qE '^TRACE_TAG=' "$ENV_FILE"; then sed -i "s|^TRACE_TAG=.*|TRACE_TAG=$TRACE_TAG|" "$ENV_FILE"; else echo "TRACE_TAG=$TRACE_TAG" >> "$ENV_FILE"; fi
echo "Despliegue OK: $TRACE_TAG"
