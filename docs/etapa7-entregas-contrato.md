# Etapa 7 — Entregas y evidencias (contrato)

Sobre la Etapa 6 (envíos `DISPATCHED` → `OUT_FOR_DELIVERY`). Esta etapa implementa los pasos que la Etapa 6 dejó
reservados: `OUT_FOR_DELIVERY → DELIVERED | FAILED_DELIVERY` y `FAILED_DELIVERY → OUT_FOR_DELIVERY` (reprogramación).
Errores con el formato único `{"error": {"code", "message", "details"}}`. Todo bajo `/api/v1`.

## Decisiones de diseño (revisables)

1. **Sin estados nuevos de envío.** Una entrega parcial deja el envío en `FAILED_DELIVERY` con cantidades pendientes
   (`pending_quantity > 0`); la UI la muestra como «Entrega parcial». El resto se reprograma o se devuelve.
2. **Cantidades por ítem de paquete** (`shipment_items`): `delivered_quantity` y `returned_quantity`, con
   `delivered + returned ≤ quantity`. Pendiente = `quantity − delivered − returned`. Un intento no puede entregar más
   que lo pendiente (409 `delivery_exceeds_pending`), nunca más que lo despachado.
3. **Devolución solo de lo pendiente.** `POST /shipments/{id}/return` (Etapa 6) pasa a devolver (`RETURN_IN`) únicamente
   la cantidad pendiente de cada ítem; `OrderLine.returned_quantity` suma solo eso. Con pendiente total 0 → 409
   `nothing_to_return`.
4. **`OrderLine.delivered_quantity`** (informativo). El estado del pedido **no cambia** en esta etapa (sigue `SHIPPED`);
   la entrega se refleja en el envío y en el historial del pedido (evento `shipment_delivered`).
5. **Evidencia obligatoria** para `DELIVERED` y `PARTIAL`: al menos una evidencia `SIGNATURE` o `PHOTO` en la misma
   solicitud (422 `evidence_required`). En `FAILED` es opcional.
6. **Ubicación siempre «declarada».** Se guarda lo que informa el usuario (`declared_latitude/longitude`,
   `declared_location_text`) con `location_source = "DECLARED"` fijo. Nunca se llama «verificada»/GPS.
7. **Máximo de intentos fallidos**: `DELIVERY_MAX_ATTEMPTS` (def. 3). Alcanzado → no se puede reprogramar (409
   `max_delivery_attempts_reached`), solo devolver.
8. **El webhook de transportistas (Etapa 6) sigue rechazando** `DELIVERED`/`FAILED_DELIVERY` (`transition_not_supported`):
   una entrega solo se confirma con receptor y evidencia registrados en TRACE.
9. **Evidencias inmutables.** Nunca se borran ni sobrescriben: se pueden **anular** (`void`) con motivo, usuario y fecha
   (auditable); el archivo y su hash permanecen. Los intentos son inmutables.

## Modelo (PostgreSQL)

- `delivery_attempts`: `id, number ("INT-000001", secuencia), shipment_id, customer_id, carrier_id, attempt_number
  (1,2,… por envío; único (shipment_id, attempt_number)), attempted_at (declarada por el operador, ≤ ahora+30 s y ≥ despacho),
  result (DELIVERED | PARTIAL | FAILED), receiver_name|null (obligatorio en DELIVERED/PARTIAL), receiver_document|null,
  receiver_relationship|null, failure_reason|null (ABSENT | WRONG_ADDRESS | REFUSED | ADDRESS_INACCESSIBLE | CLOSED |
  OTHER; obligatorio en FAILED y PARTIAL), notes|null, delivery_address (JSONB, copia del destino del envío), declared_latitude
  |null, declared_longitude|null, declared_location_text|null, location_source ('DECLARED'), recorded_by_id,
  recorded_by_carrier_user (bool), idempotency_key (único por (customer_id, idempotency_key)), created_at`.
  Inmutable (trigger `trace_append_only`).
- `delivery_attempt_items`: `id, attempt_id, shipment_item_id, customer_id, delivered_quantity (> 0)`; únicos
  (attempt_id, shipment_item_id); FK compuesta de propiedad con el ítem.
- `delivery_evidences`: `id, attempt_id, shipment_id, customer_id, evidence_type (SIGNATURE | PHOTO | DOCUMENT),
  file_name, stored_name (único), content_type (JPEG/PNG/WEBP; DOCUMENT también PDF), size_bytes (1..10 MB), sha256,
  description|null, captured_at (declarada), declared_latitude|null, declared_longitude|null, location_source
  ('DECLARED'), uploaded_by_id, uploaded_at, voided_at|null, voided_by_id|null, void_reason|null`. Solo se puede
  actualizar el trío de anulación (una vez); no hay DELETE (trigger).
- `delivery_reschedules`: `id, shipment_id, customer_id, from_attempt_id, scheduled_for (date, ≥ hoy), reason|null,
  recorded_by_id, created_at`. Inmutable.
- `shipment_items` agrega `delivered_quantity`, `returned_quantity` (default 0, CHECK ≤ quantity, solo crecen).
  `order_lines` agrega `delivered_quantity` (default 0, CHECK ≤ shipped_quantity).
- Triggers: el trigger de transición de envíos ya admite estas transiciones; agregar (a) `delivered_quantity`
  monótona, (b) envío `DELIVERED` ⇒ todos sus ítems con `delivered + returned = quantity` y `delivered > 0` por ítem
  entregado (suma = cantidad despachada), (c) un intento solo sobre envíos despachados.
- Permisos nuevos (45 → 48): `deliveries.read`, `deliveries.record`, `deliveries.manage`. Roles: internos
  (ADMIN, OPERATIONS_MANAGER, DISPATCH_OPERATOR, SUPPORT, AUDITOR→read) según el patrón de `shipments.*`; CARRIER:
  `shipments.read, shipments.track, deliveries.read, deliveries.record`; clientes: `deliveries.read`.
- Seguimiento: cada intento / reprogramación agrega un `ShipmentTrackingEvent` (`DELIVERED`, `FAILED_DELIVERY`,
  `OUT_FOR_DELIVERY`) con `source` `MANUAL` o `CARRIER_USER`.

## Endpoints

- `GET /shipments/{id}/delivery` [`deliveries.read`] → `{shipment {id, number, tracking_code, status}, items: [{id,
  package_number, product_sku, product_name, lot_code|null, serial_number|null, quantity, delivered_quantity,
  returned_quantity, pending_quantity}], attempts_used, max_attempts, can_record, can_reschedule, scheduled_for|null,
  attempts: Attempt[]}`.
- `GET /shipments` (Etapa 6) agrega `delivered_quantity`, `pending_quantity`, `delivery_attempts_count`,
  `scheduled_for` al resumen y el filtro `delivery_state` (`pending` = OUT_FOR_DELIVERY/FAILED_DELIVERY con pendiente).
- `POST /shipments/{id}/delivery-attempts` [`deliveries.record`] **multipart/form-data**, header `Idempotency-Key`
  obligatorio (8–64 caracteres; repetir la misma clave devuelve el intento original con 200 y
  `Idempotent-Replay: true`; otra clave con el mismo contenido no se deduplica: lo evita el control de pendiente).
  Campos: `data` (JSON) y archivos `file0`, `file1`, …
  `data = {result*, attempted_at, receiver_name, receiver_document, receiver_relationship, failure_reason, notes,
  declared_latitude, declared_longitude, declared_location_text, items: [{shipment_item_id*, delivered_quantity*}] ,
  evidences: [{field: "file0", evidence_type*, description, captured_at, declared_latitude, declared_longitude}]}`.
  - `DELIVERED`: `items` opcional (se asume todo lo pendiente); si se informa debe sumar exactamente lo pendiente.
  - `PARTIAL`: `items` obligatorio, 0 < suma < pendiente total.
  - `FAILED`: sin `items`.
  - Solo con el envío `OUT_FOR_DELIVERY` (409 `shipment_not_deliverable`). Transacción única: bloquea envío e ítems
    (`FOR UPDATE`), valida, suma `delivered_quantity` (ítems y líneas del pedido), cambia el estado del envío
    (`DELIVERED` si pendiente = 0; si no `FAILED_DELIVERY`), crea evidencias y evento de seguimiento. Los archivos se
    escriben antes del commit y se eliminan si la transacción falla.
  - Respuestas: 201 `Attempt`. Errores: 409 `shipment_not_deliverable`, 409 `delivery_exceeds_pending`
    (`details.pending`), 422 `evidence_required`, 422 `validation_error` (receptor, motivo, coordenadas fuera de rango,
    fecha futura → 422 `future_date_not_allowed`), 415 `unsupported_file_type`, 413 `file_too_large`, 409
    `idempotency_conflict` (misma clave con otro envío).
- `GET /shipments/{id}/delivery-attempts`, `GET /delivery-attempts/{id}` → `Attempt`: `{id, number, attempt_number,
  shipment {id, number}, result, attempted_at, receiver_name, receiver_document, receiver_relationship, failure_reason,
  notes, delivery_address, declared_location {latitude, longitude, text, source:"DECLARED"}, recorded_by {id, full_name}
  | null, recorded_by_carrier_user, items: [{shipment_item_id, product_sku, product_name, delivered_quantity}],
  evidences: Evidence[], created_at}`. `Evidence`: `{id, evidence_type, file_name, content_type, size_bytes, sha256,
  description, captured_at, declared_location {…, source:"DECLARED"}, uploaded_by, uploaded_at, voided, voided_at,
  void_reason}`.
- `POST /delivery-attempts/{id}/evidences` [`deliveries.record`] multipart (`file`, `evidence_type*`, `description`,
  `captured_at`, `declared_latitude/longitude`) → 201 `Evidence`. Solo quien registró el intento (o interno con
  `deliveries.manage`), sobre intentos del envío accesible.
- `GET /delivery-attempts/{id}/evidences/{evidence_id}/download` [`deliveries.read`]: mismo control de acceso del envío;
  `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff`, `Content-Disposition: attachment`.
  Evidencia anulada: la descarga queda solo para internos con `deliveries.manage` (clientes/transportistas → 404).
- `POST /delivery-attempts/{id}/evidences/{evidence_id}/void {reason*}` [`deliveries.manage`, interno] → `Evidence`;
  anular dos veces → 409 `evidence_already_voided`. No se puede anular la **última evidencia válida** de un intento
  `DELIVERED`/`PARTIAL` (409 `evidence_required`).
- `POST /shipments/{id}/reschedule` [`deliveries.record`] `{scheduled_for* (fecha ≥ hoy), reason}` →
  `FAILED_DELIVERY → OUT_FOR_DELIVERY`, devuelve `delivery` (como `GET /shipments/{id}/delivery`). 409
  `shipment_not_deliverable` si no está `FAILED_DELIVERY`; 409 `nothing_pending` sin pendiente; 409
  `max_delivery_attempts_reached` si los intentos con resultado FAILED/PARTIAL ≥ máximo.
- `POST /shipments/{id}/return` (Etapa 6): ver decisión 3.

## Alcance y acceso

- Interno: ve y registra sobre cualquier cliente (permiso). Clientes: solo `deliveries.read` de sus envíos (404 fuera
  de alcance; nunca `record`/`manage`: 403 `internal_user_required`); no ven `recorded_by`, `notes` ni datos de otros.
- Usuario transportista: solo envíos de su transportista (404 ajenos), `deliveries.read/record`; ve las evidencias
  de sus intentos. No anula evidencias.
- Aislamiento por `customer_id` en servicio y FKs compuestas. Eventos de auditoría en Mongo:
  `delivery_attempt_recorded`, `delivery_evidence_added`, `delivery_evidence_voided`, `delivery_rescheduled`.

## Frontend

- `/entregas` (cola «Para entregar»: envíos `OUT_FOR_DELIVERY` / `FAILED_DELIVERY` con pendiente; filtros y búsqueda por
  seguimiento; apta para móvil, tarjetas en pantallas chicas) y `/entregas/:shipmentId` (detalle: ítems con
  entregado/pendiente, historial de intentos con evidencias, formulario de registro de resultado, carga de evidencias
  (cámara/galería vía `<input type="file" accept="image/*" capture>`), firma dibujada en canvas exportada a PNG,
  captura opcional de ubicación declarada con `navigator.geolocation` rotulada «declarada», reprogramación y
  devolución). Menú «Entregas» deja de decir «Pronto». El seguimiento (`/seguimiento`) y el detalle del envío muestran
  intentos y evidencias. Los clientes ven resultado, receptor y evidencias, sin formularios de registro.

## Fuera de alcance

Incidencias automáticas por entrega fallida (Etapa 8), estado del pedido «Entregado», integración real con proveedores.
