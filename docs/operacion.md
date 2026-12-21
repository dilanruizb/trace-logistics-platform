# TRACE — Operación

Pila de producción: `compose.prod.yaml` (postgres, mongo, `migrate`, `db-grants`, backend, worker, frontend/nginx).
Requisitos: Docker 24+ con Compose v2.24+, un terminador TLS (Caddy, Traefik, nginx del host, balanceador) que
reenvíe HTTPS a `127.0.0.1:8080` con `X-Forwarded-Proto` y `X-Forwarded-For`.

Atajo: `alias dcp='docker compose -f compose.prod.yaml --env-file .env.production'`

## Instalar y configurar
```bash
git clone <repo> /opt/trace && cd /opt/trace
cp .env.production.example .env.production && chmod 600 .env.production
# Reemplazar cada "change-me" (openssl rand -hex 32). Ajustar CORS_ORIGINS (https), SMTP_*, NOTIFY_*.
# Secretos de webhooks salientes (opcional): .env.integrations, una variable por endpoint.
dcp config -q            # valida la configuración
```
`SECRET_KEY` y `JWT_SECRET_KEY`: distintos, >= 32 caracteres; sin ellos la app no arranca en producción.
`TRUSTED_PROXY_COUNT` = saltos reales delante del backend (nginx + terminador = 2; solo nginx = 1).

## Iniciar / detener / estado
```bash
dcp up -d --build        # primera vez: crea roles, migra, aplica privilegios, levanta todo
dcp ps                   # estado y salud
dcp logs -f backend worker
dcp stop                 # detener (conserva datos)
dcp down                 # quitar contenedores (conserva volúmenes). NUNCA "down -v" en producción
```
Primer administrador: `dcp exec backend flask users create-admin --email <correo>` (use `--password`).

## Salud
- Liveness API: `curl -fsS http://127.0.0.1:8080/api/v1/health` (estado de PostgreSQL y MongoDB; 503 si alguno cae).
- `dcp ps` muestra healthchecks de postgres, mongo, backend y frontend. El worker solo verifica conexión a la BD.
- Logs en JSON por stdout (`dcp logs`). La documentación OpenAPI no se publica; se lee desde el contenedor.

## Migraciones
Se ejecutan solas en cada `up` (servicio `migrate` con el rol dueño `trace_owner`, luego `db-grants` ajusta los privilegios
de `trace_app`). Manual: `dcp run --rm db-grants`. La aplicación corre con `trace_app` (sin DDL ni TRUNCATE).
Una migración destructiva se prueba antes en una copia restaurada de un backup.

## Pruebas
```bash
docker compose up -d --build                 # pila de desarrollo (compose.yaml)
docker compose exec backend pytest           # backend
docker compose exec frontend npm test        # frontend
(cd tests/e2e && npx playwright test)        # e2e
infrastructure/scripts/scan-secrets.sh       # secretos en árbol e historia
```
CI (`.github/workflows/ci.yml`): backend, frontend, seguridad (pip-audit, npm audit, secretos), imágenes prod
(build + arranque + health) y e2e.

## Backup y restore
```bash
infrastructure/scripts/backup.sh                       # ./backups/trace-<UTC>/ ; verifica restaurando en una base temporal
BACKUP_PASSPHRASE_FILE=/etc/trace/backup.pass infrastructure/scripts/backup.sh   # cifrado (AES-256)
infrastructure/scripts/restore.sh --verify-only backups/trace-XXXX   # comprueba un backup sin tocar nada
infrastructure/scripts/restore.sh --target-db trace_copia backups/trace-XXXX     # restaura en otra base
infrastructure/scripts/restore.sh --yes backups/trace-XXXX           # REAL y destructivo: reemplaza BD, Mongo y evidencias
```
Variables: `TRACE_ENV_FILE=.env.production`, `BACKUP_DIR`, `BACKUP_RETENTION_DAYS` (14), `BACKUP_VERIFY` (1).
Contenido: `postgres.dump` (pg_dump -Fc), `mongo.archive.gz`, `uploads.tar.gz`, `manifest.env`, `SHA256SUMS`.
Programar con cron (ver cabecera de `backup.sh`) y copiar fuera del servidor. Probar un restore real periódicamente.
Para probar contra la pila de desarrollo: `TRACE_COMPOSE_FILE=compose.yaml TRACE_UPLOADS_PATH=/app/uploads`.

## Despliegue
Manual y con aprobación: Actions > "Deploy (manual)" > Run workflow (rama/tag/SHA). Construye y publica
`ghcr.io/<owner>/trace/{backend,frontend}:<sha>`, y tras la aprobación del environment `production` ejecuta por SSH
`infrastructure/scripts/deploy.sh`: backup verificado -> pull -> migrate/db-grants -> up --wait -> health.
Configuración previa (una vez): environment `production` con revisores obligatorios, secretos `DEPLOY_HOST`,
`DEPLOY_USER`, `DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS`, variable `DEPLOY_PATH`; en el servidor, `.env.production` y el
repo clonado. Sin Actions, a mano en el servidor: `git pull && TRACE_TAG=<sha> infrastructure/scripts/deploy.sh`.

## Actualizar
`git pull` y `TRACE_TAG=<etiqueta> infrastructure/scripts/deploy.sh` (o `dcp up -d --build` si se construye en el
servidor). Si el despliegue no queda sano, `deploy.sh` falla antes de registrar la nueva etiqueta.

## Rollback
1. Aplicación: `TRACE_TAG=$(cat .deploy-previous-tag) infrastructure/scripts/deploy.sh` (imágenes anteriores).
2. Si la migración nueva ya cambió el esquema y es incompatible: detener (`dcp stop backend worker frontend`), restaurar el
   backup tomado por el despliegue (`restore.sh --yes backups/trace-<último>`), y recién entonces volver a la etiqueta anterior.
   Las migraciones no se revierten automáticamente (los downgrades solo se usan en desarrollo y CI).
3. Verificar `/api/v1/health` y `dcp ps`.

## Notificaciones
El servicio `worker` ejecuta `flask notifications dispatch --loop`. Sin `SMTP_HOST` el canal email queda deshabilitado y
la aplicación lo informa; los webhooks salientes usan secretos por nombre de variable (`.env.integrations`).
