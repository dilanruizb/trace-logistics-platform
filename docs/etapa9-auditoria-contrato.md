# Etapa 9 — Auditoría y trazabilidad integral (contrato)

Errores con el formato único `{"error": {"code", "message", "details"}}`; todo bajo `/api/v1`.

## Diagnóstico del mecanismo actual

Hasta la Etapa 8 la auditoría eran eventos en MongoDB (`events`) escritos **después del commit y en modo best-effort**
(~97 puntos de llamada con payloads libres). Si Mongo cae o el proceso muere entre el commit y la escritura, el evento
se pierde: no es confiable como registro de auditoría. PostgreSQL ya tiene historiales propios por módulo
(`order_events`, `shipment_tracking_events`, `incident_events`, `inventory_movements`…), pero no un registro uniforme.

## Decisiones de diseño (revisables)

1. **Fuente de verdad de la auditoría = PostgreSQL**, tabla `audit_log`, escrita **por triggers de fila en la misma
   transacción** que el cambio auditado (no puede perderse ni omitirse desde el código de aplicación, y no depende de
   que cada servicio «se acuerde» de registrar). Es **append-only** (trigger: sin UPDATE/DELETE).
2. **Eventos transaccionales vs. técnicos.** `audit_log` (PostgreSQL) = hechos de negocio auditables. MongoDB
   (`events`, `integration_logs`) y los logs de aplicación = registros técnicos/integración, **no autoritativos** y
   no se consultan como auditoría. El código existente de Mongo no se toca.
3. **Publicación a MongoDB confiable (outbox por marca de agua).** `flask audit publish` lee `audit_log` por `id`
   creciente desde una marca de agua guardada en PostgreSQL (`audit_publication`), hace *upsert* idempotente en la
   colección `audit_events` de Mongo (clave `_id = audit_id`) y avanza la marca solo tras confirmar el lote:
   entrega *at-least-once* + upsert = sin duplicados. Solo publica filas con más de 30 s de antigüedad (evita saltear
   ids de transacciones que confirman fuera de orden). `flask audit reconcile` compara por rango y republica faltantes.
   Mongo es una proyección de consulta/analítica; si cae, no hay pérdida (PostgreSQL conserva todo).
4. **Integridad por cadena de hashes por entidad.** Cada fila guarda `prev_hash` (hash de la fila anterior de la misma
   entidad) y `row_hash = sha256(canonical(contenido) || prev_hash)` calculados por el trigger. `GET /audit/integrity` y
   `flask audit verify` recalculan y detectan alteraciones, borrados o reordenamientos de una entidad.
5. **Atribución del actor.** La aplicación fija `trace.actor_id`, `trace.actor_type`, `trace.source`, `trace.request_id`,
   `trace.ip` por transacción (`set_config(..., true)`, reaplicado en `after_begin`). Si falta actor, el trigger usa
   `updated_by_id`/`created_by_id` de la fila; si tampoco hay: `actor_type = 'SYSTEM'`. Orígenes: `API`, `CLI`,
   `WEBHOOK`, `MIGRATION`.
6. **Datos sensibles**: columnas `password_hash`, `token_hash`, `secret*` y similares nunca se copian: se registra el
   nombre de la columna en `redacted_columns`. Los diffs omiten ruido (`updated_at`, `row_version`).
7. **Retención**: el registro se conserva indefinidamente; la aplicación no tiene ruta de borrado. El archivado/purga es un
   procedimiento de operación (Etapa 11) con rol de base de datos dedicado; se documenta como limitación (el dueño de la
   tabla puede hacer `TRUNCATE`: en producción la app debe correr con un rol no dueño, Etapa 11).
8. **Acceso**: la auditoría cruda (`/audit/*`) es solo para internos con `audit.read`. La trazabilidad
   (`/traceability/*`) la leen también clientes sobre lo propio, **sin actores, notas internas ni ubicaciones**
   (solo código de depósito).

## Modelo (PostgreSQL)

- `audit_log`: `id (bigint identity)`, `audit_id (uuid, único)`, `occurred_at (clock_timestamp)`, `entity_type (nombre de
  tabla)`, `entity_id (uuid)`, `operation (INSERT | UPDATE)`, `event_type (p. ej. "shipments.updated", "orders.status_changed")`,
  `customer_id|null` (de la fila si existe), `actor_user_id|null`, `actor_type (USER | CARRIER_API | SYSTEM)`, `source`,
  `request_id|null`, `ip_address|null`, `status_from|null`, `status_to|null` (si cambió `status`), `changes (jsonb:
  {col: {old, new}} para UPDATE, {col: new} para INSERT)`, `redacted_columns (text[])`, `prev_hash`, `row_hash`.
  Índices por `(entity_type, entity_id, id)`, `(customer_id, occurred_at)`, `(actor_user_id, occurred_at)`,
  `(event_type, occurred_at)`, `occurred_at`.
- `audit_publication`: una fila `{id=1, last_audit_id, updated_at}`.
- Función genérica `trace_audit_row()` y un trigger `trg_audit_<tabla>` (AFTER INSERT OR UPDATE) en las tablas de
  negocio: usuarios y roles (`users`, `user_roles`, `roles`, `role_permissions`), maestros (`customers`, `customer_contacts`,
  `categories`, `products`, `product_identifiers`, `lots`, `serials`), depósitos (`warehouses`, `locations`),
  recepciones (`receipt_orders`, `receipts`, `receipt_discrepancies`), inventario (`inventory_movements`,
  `stock_reservations`), solicitudes y aprobaciones, pedidos (`orders`, `order_lines`), picking, transportistas
  (`carriers` y sus servicios/contactos/cobertura), envíos (`shipments`, `shipment_packages`, `shipment_items`,
  `dispatches`), entregas (`delivery_attempts`, `delivery_evidences`, `delivery_reschedules`), incidencias
  (`incidents`, `incident_types`, `incident_resolutions`). **Excluidas**: saldos derivados (`stock_balances`), tablas ya
  append-only de historial (`order_events`, `shipment_tracking_events`, `incident_events`, `incident_comments`) y tokens de sesión.
  El conjunto exacto lo fija el ingeniero de base de datos leyendo los modelos y se documenta en la migración.
- Permisos (54 → 56): `audit.read` ya existía desde la Etapa 2; se agregan `audit.verify` y `traceability.read`. `audit.read`: SUPER_ADMIN,
  LOGISTICS_ADMIN, AUDITOR; `audit.verify`: SUPER_ADMIN, AUDITOR; `traceability.read`: todos los roles internos
  salvo CARRIER, y CUSTOMER_USER (acotado a su cliente).

## Endpoints

- `GET /audit/events?entity_type&entity_id&event_type&operation&actor_id&customer_id&source&request_id&status_to&date_from&date_to&q&page&page_size`
  [`audit.read`, interno] → página de `AuditEvent` ordenada por `id` desc.
- `GET /audit/events/{audit_id}` → detalle con `changes`.
- `GET /audit/entities/{entity_type}/{entity_id}` → historial cronológico de una entidad (mismos controles).
- `GET /audit/integrity?entity_type&entity_id` [`audit.verify`] → `{checked, ok, first_broken: {audit_id, reason}|null}`;
  sin entidad, verifica las últimas N (def. 1000) filas y devuelve el mismo formato.
- `GET /audit/entity-types` → catálogo de tipos auditados con etiqueta en español.
- `GET /traceability/timeline/{kind}/{id}` [`traceability.read`], `kind` ∈ `order | receipt | shipment`: línea de tiempo
  cronológica del origen al fin, armada desde los historiales transaccionales de PostgreSQL: pedido (solicitud, aprobación,
  reservas, preparación, envíos, despachos, entregas, incidencias), recepción (orden, recepción, discrepancias,
  movimientos, incidencias), envío (alta, paquetes, despacho, seguimiento, intentos de entrega y evidencias, devolución,
  incidencias). Cada evento: `{id, occurred_at, kind, title, description, ref {type, id, number}|null, quantity|null,
  warehouse_code|null, actor {id, full_name}|null (solo internos), data}`.
- `GET /traceability/products/{product_id}` · `/lots/{lot_id}` · `/serials/{serial_id}` [`traceability.read`]
  filtros `date_from, date_to, kind, lot_id, serial_id, page, page_size` → trayectoria: recepciones, ubicaciones y
  movimientos, lotes, series, reservas, preparaciones, despachos, entregas e incidencias; más un resumen actual
  (`stock_by_location` solo internos, `status`, `owner`).
- `GET /traceability/search?q` → busca producto (SKU/código), lote, serie y números de documentos (PED-, ENV-, REC-, INC-…)
  dentro del alcance y devuelve accesos directos.
- Errores: 403 `forbidden` / `internal_user_required` (clientes en `/audit/*`), 404 fuera de alcance, 422 filtros inválidos.

## CLI

`flask audit publish [--batch N]`, `flask audit reconcile --from-id --to-id`, `flask audit verify [--entity-type --entity-id | --last N]`,
`flask audit stats`. El registro (`audit_log`) lo crean los triggers; los comandos son idempotentes.

## Frontend

`/auditoria` (listado con filtros por entidad, actor, cliente, tipo, fechas y origen; detalle con diff antes/después y
cadena de hash; verificación de integridad de una entidad), `/trazabilidad` (buscador y accesos), `/trazabilidad/productos/:id`,
`/trazabilidad/lotes/:id`, `/trazabilidad/series/:id` (trayectoria), `/trazabilidad/:kind/:id` (línea de tiempo de pedido,
recepción o envío). Acceso «Línea de tiempo» desde detalle de pedido, recepción y envío, y «Trayectoria» desde producto,
lote y serie. Menú: «Auditoría» y «Trazabilidad» dejan de ser «Pronto» si existen. Clientes: solo trazabilidad de lo propio.

## Fuera de alcance

Exportaciones y reportes (Etapa 10), rol de base de datos no dueño y política de purga (Etapa 11), reescritura de los eventos
de Mongo existentes.
