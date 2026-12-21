# Etapa 11 — Integraciones, notificaciones, calidad final y despliegue (contrato)

Rama `feature/release-readiness` (sobre `feature/reports`). Sin despliegues, commits ni pushes sin autorización.
Regla transversal: **nada simulado como real**. Sin credenciales SMTP/transportista configuradas, el canal queda
`SKIPPED`/deshabilitado y así se informa; jamás se marca «enviado».

## 1. Notificaciones (alcance real)
Canales: `in_app` (funciona siempre) y `email` (adaptador SMTP desacoplado; activo solo con `SMTP_HOST` etc. en entorno).
Eventos (`event_type`): `receipt.confirmed`, `receipt.discrepancy`, `order.approved`, `order.rejected`, `order.picked`,
`shipment.dispatched`, `shipment.status_changed`, `delivery.recorded`, `incident.opened`, `incident.resolved`.

Tablas (database-engineer; auditadas por el trigger genérico salvo las de alto volumen, justificar):
- `notifications`: `id`, `user_id` FK, `customer_id` NULL FK, `event_type`, `title`, `body` (sin datos de otro cliente), `entity_type`, `entity_id`, `created_at`, `read_at`.
- `notification_outbox`: `id`, `event_type`, `customer_id` NULL, `entity_type`, `entity_id`, `payload` jsonb (mínimo), `dedupe_key` UNIQUE (idempotencia), `created_at`, `processed_at`. Se inserta **en la misma transacción** que el hecho de negocio.
- `notification_preferences`: `user_id`, `event_type`, `channel` (in_app|email), `enabled`; UNIQUE (user_id,event_type,channel). Por defecto: in_app habilitado, email deshabilitado.
- `notification_deliveries`: `id`, `notification_id` FK, `channel`, `status` (PENDING|SENT|FAILED|SKIPPED), `attempts`, `next_attempt_at`, `last_error`, `sent_at`; UNIQUE (notification_id,channel).
- `integration_endpoints` (webhooks salientes por cliente): `id`, `customer_id` FK NOT NULL, `name`, `url` (https obligatorio en producción), `event_types` text[], `secret_env` (NOMBRE de la variable de entorno con el secreto; el secreto nunca se guarda en BD), `is_active`, timestamps.
- `integration_deliveries`: `id`, `endpoint_id` FK, `outbox_id` FK, `status`, `attempts`, `next_attempt_at`, `last_status_code`, `last_error`; UNIQUE (endpoint_id,outbox_id).

Reglas de destinatarios (backend): un evento con `customer_id` X llega solo a usuarios internos con permiso de lectura de ese dominio y a usuarios externos de X; nunca a otro cliente. Eventos sin cliente → solo internos. El contenido nunca incluye datos de otros clientes.

Procesamiento: `flask notifications dispatch [--once|--loop]` toma outbox no procesado (`FOR UPDATE SKIP LOCKED`), genera `notifications` + `notification_deliveries`, entrega email (adaptador SMTP) y webhooks (cliente HTTP con timeout, firma HMAC-SHA256 `X-Trace-Signature`, `X-Trace-Event-Id`, reintentos con backoff exponencial, máx. `NOTIFY_MAX_ATTEMPTS`=6, luego FAILED). Idempotente. Registro de eventos de integración en Mongo `integration_logs` (best-effort).

Permisos nuevos: `notifications.read` (propias; todos los roles con acceso a la plataforma), `integrations.manage` (admin: endpoints y reintentos). Catálogo 57 → 59 (database-engineer ajusta conteos).

API (`/api/v1`): `GET /notifications` (propias, paginadas, `unread_only`), `GET /notifications/unread-count`, `POST /notifications/{id}/read`, `POST /notifications/read-all`, `GET|PUT /notification-preferences`, `GET|POST|PATCH /integrations/endpoints` (+ `POST /integrations/endpoints/{id}/test` envía evento `ping` real y reporta el resultado real), `GET /integrations/deliveries` (filtrable, con estado), `POST /integrations/deliveries/{id}/retry`, `GET /integrations/status` (qué canales están configurados: SMTP sí/no, endpoints activos).
Ganchos: un helper `app/modules/notifications/emit.py::emit(event_type, customer_id, entity_type, entity_id, payload)` que los servicios existentes llaman al final de la operación (mínimo cambio en cada servicio, sin alterar reglas de negocio).

Integraciones entrantes: se mantiene el webhook de transportistas (Etapa 6). Lectores de código de barras: ya cubiertos por búsqueda por identificador (Etapa 3); documentar. APIs reales de transportistas y sistemas de clientes: **pendientes, no se inventan** (solo interfaces).

## 2. Frontend
Campana de notificaciones en la cabecera (contador de no leídas, lista, marcar leída), página `/notificaciones`, página de preferencias, `/integraciones` (solo `integrations.manage`: endpoints, entregas con estado y reintento, estado de canales mostrando «SMTP no configurado» cuando corresponda).

## 3. Seguridad (auditoría)
Revisar y reportar con severidad (crítica/alta/media/baja) y corregir críticas/altas: autenticación, autorización (test automatizado que recorre `app.url_map` y exige permiso o allowlist explícita), aislamiento multicliente, sesiones/cookies, CORS, CSRF, validación, subida de archivos, secretos (escaneo del repo y de la historia), dependencias (`pip-audit`, `npm audit`), exposición de datos, logs (sin secretos/PII), permisos de BD (rol de aplicación no dueño, sin TRUNCATE/DDL; ver §4), cabeceras (CSP ya existe).

## 4. Infraestructura (devops-security-engineer)
`compose.prod.yaml` (sin puertos de BD expuestos, usuarios no root, límites, restart, healthchecks, volúmenes, red interna, servicio `worker` de notificaciones), `.env.production.example` (sin secretos reales), rol de BD `trace_app` no dueño (migraciones con rol propietario separado), endpoints `GET /health` (liveness) y `/health/ready` (readiness), scripts `infrastructure/scripts/{backup,restore}.sh` (pg_dump/pg_restore y mongodump/mongorestore, cifrado opcional, verificación de restauración), CI (job de seguridad, build de imágenes prod) y workflow de despliegue **manual** (`workflow_dispatch`, con environment protegido, sin secretos en el repo, sin ejecutarlo), `docs/operacion.md` (instalar, configurar, iniciar, detener, actualizar, migraciones, pruebas, backup, restore, despliegue, rollback) breve y práctico.

## 5. Calidad
Escenario E2E completo de 14 pasos (alta de cliente → historial) y variantes parcial/faltante/devolución/incidencia; pruebas de concurrencia de inventario y de recuperación ante errores (outbox reintentable, caída de SMTP/webhook), A/B para notificaciones e integraciones, migraciones desde base limpia. Rendimiento: medir consultas lentas (EXPLAIN en las más usadas), reportes, paginación; optimizar solo con evidencia.

## 6. Informe final
Funcionalidades, arquitectura, pruebas y resultados, vulnerabilidades halladas/corregidas, integraciones funcionales y pendientes, rendimiento medido, despliegue/rollback, limitaciones y riesgos. No afirmar «listo para producción» con críticos abiertos, pruebas sin ejecutar o integraciones esenciales pendientes.
