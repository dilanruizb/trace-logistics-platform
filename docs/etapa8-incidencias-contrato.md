# Etapa 8 — Incidencias y resolución (contrato)

Módulo centralizado `backend/app/modules/incidents/` (el paquete ya existe vacío). Errores con el formato único
`{"error": {"code", "message", "details"}}`; todo bajo `/api/v1`. PostgreSQL es la fuente de verdad (incluido el
historial de la incidencia); Mongo recibe auditoría best-effort post-commit.

## Decisiones de diseño (revisables)

1. **Una incidencia nunca modifica operaciones confirmadas.** Resolver no toca inventario, recepciones ni entregas:
   si hace falta corregir, el operador usa los procedimientos compensatorios de cada módulo (ajuste/movimiento
   compensatorio, devolución, nueva recepción) y lo **referencia** en la resolución (`compensation_reference`).
2. **Tipos configurables**: tabla `incident_types` con los 11 tipos de la especificación como datos semilla
   (marcados `is_system`, no borrables); se pueden crear tipos nuevos y activar/desactivar (sin borrado físico).
3. **Operación relacionada = como máximo una** (columna FK por entidad, con FK compuesta de propiedad por cliente):
   `receipt_order_id`, `receipt_id`, `receipt_discrepancy_id`, `order_id`, `picking_order_id`, `shipment_id`,
   `delivery_attempt_id`, `dispatch_id`. Se informa con `related: {type, id}` y el backend valida que exista, sea del mismo
   cliente y (usuarios de cliente) esté en su alcance. Producto, lote, serie y cantidad son opcionales y coherentes
   entre sí (lote/serie del producto y del cliente; cantidad > 0 solo con producto).
4. **Clientes pueden reportar** incidencias sobre lo propio, comentar públicamente y consultar las suyas; no asignan,
   no cambian estado, no ven comentarios internos ni datos internos (responsable asignado: solo nombre; notas
   internas ocultas). **Usuarios transportista: sin acceso** (403).
5. **Cierre**: `RESOLVED → CLOSED`. Si el tipo tiene `requires_closure_approval`, cierra otro usuario distinto de quien
   resolvió y con `incidents.approve_closure` (segregación de funciones: 409 `closure_requires_different_user`); si no,
   cierra cualquier usuario con `incidents.manage`.
6. **Sin creación automática** de incidencias desde otros módulos (se reportan manualmente; los módulos muestran un
   acceso «Reportar incidencia»). Queda explícito como alcance futuro.
7. **Evidencias y comentarios son inmutables**: no se borran ni editan; las evidencias se anulan con motivo (auditable).

## Estados y transiciones (cualquier otra → 409 `invalid_incident_transition`)

`OPEN` (abierta) · `IN_ANALYSIS` (en análisis) · `ASSIGNED` (asignada) · `IN_RESOLUTION` (en resolución) ·
`RESOLVED` (resuelta) · `CLOSED` (cerrada) · `REOPENED` (reabierta).

| Desde | Hacia | Cómo / condiciones |
|---|---|---|
| — | `OPEN` | alta (`ASSIGNED` si el alta ya trae responsable, solo internos) |
| `OPEN`, `REOPENED` | `IN_ANALYSIS` | `POST /transition` |
| `OPEN`, `IN_ANALYSIS`, `REOPENED` | `ASSIGNED` | `POST /assign` |
| `ASSIGNED` | `IN_ANALYSIS` | `POST /transition` |
| `IN_ANALYSIS`, `ASSIGNED`, `REOPENED` | `IN_RESOLUTION` | `POST /transition` (requiere responsable: 409 `assignee_required`) |
| `IN_RESOLUTION` | `IN_ANALYSIS` | `POST /transition {comment*}` |
| `IN_RESOLUTION` | `RESOLVED` | `POST /resolve` |
| `RESOLVED` | `CLOSED` | `POST /close` |
| `RESOLVED`, `CLOSED` | `REOPENED` | `POST /reopen {reason*}` (`incidents.reopen`) |

Reasignar (`/assign`) no cambia el estado salvo `OPEN/IN_ANALYSIS/REOPENED → ASSIGNED`; en `IN_RESOLUTION` solo cambia
el responsable. No se asigna en `RESOLVED`/`CLOSED` (409 `incident_not_editable`).

## Modelo

- `incident_types`: `id, code (único, ^[A-Z][A-Z0-9_]{2,39}$), name, description, default_priority, requires_closure_approval,
  is_system, is_active` + auditoría. Semilla: `SHORTAGE` Faltantes, `OVERAGE` Sobrantes, `DAMAGED_GOODS` Mercadería
  dañada, `INVENTORY_DIFFERENCE` Diferencias de inventario, `PICKING_ERROR` Error de preparación, `DISPATCH_ERROR` Error de
  despacho, `FAILED_DELIVERY` Entrega fallida, `DELAY` Demora, `LOSS` Pérdida (aprobación de cierre), `DOCUMENT_ISSUE`
  Problemas documentales, `TRANSPORT_ISSUE` Problemas de transporte.
- `incidents`: `id, number ("INC-000001", secuencia), type_id, customer_id, warehouse_id|null, title (≤ 200), description,
  priority (LOW | NORMAL | HIGH | CRITICAL), status, occurred_at (≤ ahora+30 s), reporter_id, reporter_is_customer,
  assignee_id|null, related FKs (≤ 1), product_id|null, lot_id|null, serial_id|null, quantity|null, resolved_at|null,
  closed_at|null, closed_by_id|null, reopened_count, version` + auditoría. Inactivos tipos: no se usan para altas nuevas
  (409 `incident_type_inactive`).
- `incident_events` (inmutable, historial único de la incidencia): `id, incident_id, customer_id, event_type (CREATED |
  STATUS_CHANGED | ASSIGNED | REASSIGNED | PRIORITY_CHANGED | COMMENT_ADDED | EVIDENCE_ADDED | EVIDENCE_VOIDED |
  RESOLVED | CLOSED | REOPENED), from_status, to_status, actor_id, is_internal (oculto a clientes), data (JSONB), created_at`.
- `incident_comments` (inmutable): `id, incident_id, customer_id, author_id, body (≤ 4000), is_internal, created_at`.
- `incident_resolutions` (inmutable; una por cada resolución, varias si se reabre): `id, incident_id, customer_id,
  cause*, corrective_action*, result (CORRECTED | COMPENSATED | NO_ACTION_REQUIRED | CLIENT_NOTIFIED | CLAIM_FILED |
  OTHER), notes, compensation_reference_type|null (INVENTORY_MOVEMENT | RECEIPT | SHIPMENT | DELIVERY_ATTEMPT | ORDER),
  compensation_reference_id|null (validado: existe y es del mismo cliente), resolved_by_id, resolved_at, closure:
  {approved_by_id, closed_at, notes}|null`.
- `incident_evidences` (como las de entregas): `id, incident_id, customer_id, evidence_type (PHOTO | DOCUMENT),
  file_name, stored_name, content_type, size_bytes, sha256, description, uploaded_by_id, uploaded_at, voided_*`.
  Archivos JPEG/PNG/WEBP (PDF solo DOCUMENT) ≤ 10 MB, misma validación que `core/uploads.py`, área `incidents`.
- Triggers / constraints: transición de estado válida y status inicial; eventos/comentarios/resoluciones append-only;
  evidencias sin DELETE y anulables una vez; no pasar a `RESOLVED` sin una resolución; `CLOSED` con `closed_at` y
  `closed_by`; `ck` de una sola relación; FKs compuestas de propiedad por `customer_id` en todas las tablas hijas.
- Permisos nuevos (48 → 54): `incidents.read`, `incidents.create`, `incidents.manage`, `incidents.approve_closure`,
  `incidents.reopen`, `incidents.configure`. SUPER_ADMIN y LOGISTICS_ADMIN todos; SUPERVISOR todos menos `configure`;
  DISPATCH_OPERATOR `read, create, manage`; AUDITOR `read`; CUSTOMER_USER `read, create`; CARRIER ninguno.

## Endpoints

- Tipos: `GET /incident-types?is_active` [`incidents.read`] · `POST /incident-types` · `PATCH /incident-types/{id}` ·
  `POST /incident-types/{id}/disable|enable` [`incidents.configure`, interno]. 409 `incident_type_code_already_exists`,
  409 `incident_type_in_use` al desactivar un tipo de sistema con incidencias abiertas no aplica: desactivar siempre se
  permite salvo tipos `is_system` con incidencias abiertas (409 `incident_type_in_use`).
- `GET /incidents?q (número, título)&status&type_id&priority&customer_id&warehouse_id&assignee_id&reporter_id&mine&open_only&related_type&related_id&product_id&date_from&date_to&page&page_size`
- `POST /incidents` [`incidents.create`] `{type_id*, customer_id (obligatorio para internos; ignorado/forzado en clientes),
  warehouse_id, title*, description*, priority (def. del tipo), occurred_at, related {type, id}, product_id, lot_id,
  serial_id, quantity, assignee_id (solo internos)}` → 201.
- `GET /incidents/{id}` → incidencia + `type`, `related {type, id, number, label}`, `assignee {id, full_name}`, `reporter`,
  `evidences`, `resolutions`, `comments_count`, `available_actions`. Fuera de alcance → 404.
- `GET /incidents/{id}/timeline` → eventos cronológicos (para clientes sin eventos `is_internal`).
- `POST /incidents/{id}/assign {assignee_id*, comment}` · `POST /incidents/{id}/transition {status*, comment}` ·
  `POST /incidents/{id}/priority {priority*, reason*}` · `POST /incidents/{id}/resolve {cause*, corrective_action*, result*,
  notes, compensation_reference {type, id}}` · `POST /incidents/{id}/close {notes}` · `POST /incidents/{id}/reopen
  {reason*}` — [`incidents.manage` / `approve_closure` / `reopen`, internos]. Concurrencia: `SELECT … FOR UPDATE`.
- `GET/POST /incidents/{id}/comments` [`incidents.read` / `incidents.create`] `{body*, is_internal}` (clientes: siempre
  público; `is_internal` ignorado).
- `POST /incidents/{id}/evidences` multipart (`file*, evidence_type*, description`) · `GET
  /incidents/{id}/evidences/{eid}/download` · `POST /incidents/{id}/evidences/{eid}/void {reason*}` (interno con `manage`).
  Se puede adjuntar mientras no esté `CLOSED` (409 `incident_not_editable`); clientes solo en las suyas.
- Resumen: `GET /incidents/summary` → conteos por estado y prioridad dentro del alcance del usuario.
- Códigos: 409 `invalid_incident_transition`, `assignee_required`, `incident_not_editable`, `closure_requires_different_user`,
  `incident_type_inactive`, `evidence_already_voided`; 422 `validation_error`, `invalid_related_reference`,
  `assignee_not_eligible`, `future_date_not_allowed`; 403 `internal_user_required`; 404 fuera de alcance.

## Alcance y acceso

Interno según permisos y alcance de cliente (`apply_customer_filter`); clientes solo lo propio. Todo filtrado por
`customer_id` en servicios; la operación relacionada debe pertenecer al mismo cliente. Responsable: interno activo con
`incidents.manage`. Eventos de auditoría Mongo: `incident_created`, `incident_assigned`, `incident_status_changed`,
`incident_resolved`, `incident_closed`, `incident_reopened`, `incident_comment_added`, `incident_evidence_added|voided`.

## Frontend

`/incidencias` (listado con filtros y pestañas Abiertas/Mías/Todas, resumen), `/incidencias/nueva` (formulario con tipo,
cliente, operación relacionada, producto/lote/serie/cantidad, evidencias), `/incidencias/:id` (detalle: datos,
operación relacionada con enlace, línea de tiempo, comentarios públicos/internos, evidencias, resolución, acciones
según `available_actions`: asignar/reasignar, analizar, resolver, cerrar, reabrir, cambiar prioridad), configuración de
tipos `/incidencias/tipos` (interno con `configure`). Acceso «Reportar incidencia» desde detalle de pedido, envío y
recepción. «Incidencias» en el menú deja de ser «Pronto». Clientes: listado/alta/detalle propios sin controles internos.

## Fuera de alcance

Creación automática desde otros módulos, SLA/vencimientos, notificaciones (Etapa 11), reportes (Etapa 10).
