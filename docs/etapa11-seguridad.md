# Etapa 11 — Auditoría de seguridad (infraestructura y revisión de la aplicación)

Fecha: 2026-12-21 · Rama `feature/release-readiness` · Alcance: dependencias, secretos, contenedores, nginx, CORS,
cookies/CSRF, configuración de producción, logs, permisos de BD. No se modificó código de backend/frontend.

## 1. Evidencia ejecutada

| Control | Comando | Resultado |
|---|---|---|
| Dependencias Python | `pip-audit -r backend/requirements.txt` y `-r backend/requirements-dev.txt` | No known vulnerabilities found (ambos) |
| Dependencias JS | `npm audit --omit=dev` y `npm audit` en `frontend/` | found 0 vulnerabilities (ambos) |
| Secretos, árbol | `infrastructure/scripts/scan-secrets.sh` (patrones AKIA, llaves privadas, ghp_/github_pat_, xox, sk-, AIza, JWT; asignaciones literales fuera de pruebas) | Sin hallazgos |
| Secretos, historia | mismo script sobre `git log -p --all` (líneas añadidas) | Sin hallazgos de alta confianza. Solo credenciales de demostración/prueba en fixtures (`Trace-Demo-2026!`, etc.) |
| Archivos sensibles | `git log --all --name-only` filtrando `.env*`, `*.pem`, `*.key` | Solo `.env.example`; `.env` está sin seguimiento e ignorado |
| Imágenes y pila prod | build real de `target prod` (backend y frontend) y arranque de `compose.prod.yaml` | Ver informe; cabeceras, usuarios, privilegios y cookies verificados en vivo |

La red del proxy permitió `pip-audit` y `npm audit` sin alternativa.

## 2. Hallazgos

Severidad: crítica / alta / media / baja / info. Estado: Corregido (infra, en este cambio), Abierto (código de la
aplicación: se reporta, no se edita aquí), Aceptado.

### Infraestructura

| ID | Hallazgo | Severidad | Estado | Corrección |
|---|---|---|---|---|
| I-1 | La app podía correr con un único rol de BD dueño del esquema (podía TRUNCATE/DDL) | Alta | Corregido | Producción: `trace_owner` (solo migraciones) y `trace_app` (DML; sin TRUNCATE/DDL; `audit_log` solo SELECT/INSERT; `alembic_version` sin acceso). `postgres-init-prod/01-roles.sh` + `postgres-post-migrate.sh`. Verificado: `TRUNCATE`, `CREATE TABLE`, `UPDATE/DELETE audit_log` y `alembic_version` -> `permission denied` |
| I-2 | La app usaba el root de MongoDB | Media | Corregido | Usuario `readWrite` solo sobre `MONGO_DB` (`mongo-init-prod/01-app-user.sh`) |
| I-3 | Imagen prod del frontend: nginx como root en el puerto 80, etiqueta flotante `nginx:alpine` | Media | Corregido | `nginxinc/nginx-unprivileged:1.27-alpine` (uid 101, puerto 8080); verificado `uid=101(nginx)` |
| I-4 | Sin HSTS (el nginx escucha HTTP detrás del terminador TLS) | Media | Corregido | `Strict-Transport-Security` emitido cuando el terminador envía `X-Forwarded-Proto: https` (verificado con y sin la cabecera) |
| I-5 | La imagen prod del backend no podía escribir evidencias (`/app` de root, rootfs de solo lectura) | Media | Corregido | `UPLOAD_DIR=/var/lib/trace/uploads` propiedad de `trace` + volumen nombrado; verificado escritura y backup/restore de evidencias |
| I-6 | OpenAPI público en producción (revela toda la superficie de la API) | Baja | Corregido | nginx responde 404 en `/api/docs/` (verificado) |
| I-7 | Log de acceso de gunicorn con query string (puede llevar emails/filtros) | Baja | Corregido | `--access-logformat` con solo método y ruta (verificado en logs) |
| I-9 | PostgreSQL/MongoDB alcanzables desde el host | Media (solo prod) | Corregido | `compose.prod.yaml` no publica puertos de BD; redes `data`/`app` internas. Desarrollo sigue en 127.0.0.1 |
| I-10 | Contenedores prod con privilegios innecesarios | Baja | Corregido | `read_only`, `cap_drop: ALL`, `no-new-privileges`, `init`, límites de CPU/memoria; usuario `trace` (10001) en backend |
| I-11 | Imágenes base con etiquetas flotantes (`python:3.12-slim`, `node:22-alpine`, `postgres:16-alpine`, `mongo:7`) | Baja | Abierto | Fijar por digest en el release; reconstruir periódicamente |
| I-12 | Acciones de GitHub fijadas por etiqueta mayor (`@v4`), no por SHA; sin escaneo de vulnerabilidades de imágenes (Trivy/Grype) | Baja | Abierto | Fijar SHAs y agregar escáner de imágenes cuando haya acceso a ghcr/registro |
| I-13 | El healthcheck del worker solo prueba conexión a la BD, no que el bucle esté vivo | Baja | Corregido (sin ejecutar en pila real) | El worker escribe `NOTIFY_HEARTBEAT_FILE` y el healthcheck de `compose.prod.yaml` exige un latido de < 3 min; la sintaxis se validó con `docker compose config`, no se arrancó la pila tras este cambio |
| I-14 | `TRUSTED_PROXY_COUNT` mal configurado permite falsificar la IP (rate limit/auditoría) | Media (operativa) | Aceptado | Valor por defecto 2 (nginx + terminador TLS); documentado en `.env.production.example` y `docs/operacion.md`. Con un solo salto debe ser 1 |
| I-15 | Sin límite de tasa en nginx | Baja | Aceptado | El rate limit de login es de la app; el límite general debe ponerse en el terminador TLS/WAF (aquí `$remote_addr` sería el del terminador) |

### Aplicación (no se editó; para el coordinador / backend-developer)

| ID | Hallazgo | Severidad | Estado | Corrección sugerida |
|---|---|---|---|---|
| A-1 | No existe la prueba automatizada que recorre `app.url_map` y exige permiso o allowlist explícita (pedida en el contrato §3). `grep url_map backend/tests` sin resultados | Media | Corregido | `backend/tests/test_authorization_coverage.py`: recorre las 237 combinaciones de ruta/método; toda ruta nueva debe clasificarse; 401 sin token y 403 sin permisos |
| A-2 | `GET /api/v1/health` es público y expone versión y estado de dependencias (`backend/app/core/health.py:58`) | Baja | Aceptado | Necesario para healthchecks. El nuevo `/health/ready` no debe incluir detalles de errores; nginx publica ambos |
| A-3 | Las respuestas JSON de la API no llevan `Cache-Control: no-store` salvo `/auth/*` (`backend/app/__init__.py:11`, `SECURITY_HEADERS`) | Baja | Corregido | `Cache-Control: no-store` en todas las respuestas `/api/v1` (probado en 200/401/403/404/405/422) |
| A-4 | Swagger UI carga assets de `cdn.jsdelivr.net` sin SRI (`backend/app/core/config.py:85`) | Baja | Mitigado | En producción está desactivado por defecto (`API_DOCS_ENABLED=false`) y nginx bloquea `/api/docs/` |
| A-5 | Valores por defecto de desarrollo: `SECRET_KEY`/`JWT_SECRET_KEY` = `change-me` (`config.py:119`) y contraseña demo (`config.py:116`) | Info | Mitigado | `ProductionConfig.validate()` rechaza secretos por defecto, < 32 caracteres, iguales entre sí, CORS no https y cookies no Secure; el seed demo está bloqueado en producción (verificado: la pila arrancó con secretos válidos) |
| A-6 | `sa.text(_VERIFY_SQL.format(where=...))` (`backend/app/modules/audit/services.py:324`) | Info | Revisado, sin acción | Los fragmentos `where` son constantes del código; los valores van como parámetros enlazados |

Revisado sin hallazgos: hash de contraseñas argon2; refresh con rotación y detección de reutilización
(`auth/services.py:304-314`); cookie de refresh `HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth` y CSRF por doble envío
(verificado en vivo con `APP_ENV=production`); access token solo por `Authorization`; CORS por lista exacta con
validación https en producción (`config.py` `validate`); subida de archivos (extensión + MIME + firma + tamaño + nombre
aleatorio + chequeo de ruta, `core/uploads.py`); logs JSON sin query string ni secretos (`core/logging.py`).

## 3. No verificado

- Aislamiento multicliente y cobertura de autorización endpoint por endpoint (depende de A-1 y de las pruebas de QA).
- Pruebas dinámicas (DAST), pentest, fuzzing y análisis estático adicional (bandit/semgrep).
- Escaneo de vulnerabilidades de imágenes y de CVE del sistema base.
- Aislamiento de salida a Internet de las redes internas: en este sandbox el DNS directo no resuelve, por lo que no
  se pudo distinguir "red interna" de "sin salida del sandbox".
- TLS: lo termina un componente externo que no forma parte de este repositorio.
