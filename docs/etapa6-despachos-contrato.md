# Etapa 6 — Contrato de transportistas, despachos y envíos (API `/api/v1`)

Mismo formato de errores, paginación (`Page<T>`), cantidades (string decimal, 3 decimales; enteras para unidades
discretas y series), auditoría (`created_at, updated_at, created_by, updated_by`) y reglas de aislamiento que las
etapas anteriores (lectura fuera de alcance → 404; otro cliente → 403 `customer_scope_violation`; operación interna
por usuario externo → 403 `internal_user_required`). Toda acción es una sola transacción; eventos de auditoría en
Mongo después del commit (`carrier.*`, `shipment.*`, `dispatch.*`).

## Modelo

```
Pedido PICKED (listo para despacho)
  └─ Envío ENV-000001 (uno o varios por pedido) ── Paquetes BUL-000001 (uno o varios por envío) ── ítems
        │                                            (línea de pedido + lote/serie + cantidad)
        └─ Despacho DSP-000001 (salida física: agrupa envíos LISTOS del mismo depósito y transportista)
```

- **Envío** (`Shipment`): unidad que viaja a un destino con un transportista y un código de seguimiento interno.
  Pertenece a **un** pedido; un pedido puede tener varios envíos (división por paquetes, fechas o transportistas).
- **Despacho** (`Dispatch`): la salida del depósito. Al confirmarlo, cada envío pasa a `DISPATCHED` y su mercadería
  sale del inventario.
- **Inventario**: la mercadería empacada sigue en la ubicación de despacho, reservada para el pedido. Al confirmar el
  despacho se registra un movimiento `SHIPMENT_OUT` (consume la reserva; baja la existencia física del depósito) y
  la cantidad queda **en tránsito hacia el destino** en el envío (`shipment_items`). No hay duplicación: lo enviado ya
  no es existencia física de ningún depósito. Una devolución registra `RETURN_IN` hacia una ubicación especial
  `RETURNS` en estado `INSPECTION` (nunca directo a disponible).
- `GET /inventory/summary` agrega `outbound_in_transit_quantity` (despachado desde ese depósito y aún no entregado ni
  devuelto) y no lo suma a la física.

## Permisos

| Código | Descripción | Roles |
|---|---|---|
| `carriers.read` | Consultar transportistas | SUPER_ADMIN, LOGISTICS_ADMIN, SUPERVISOR, DISPATCH_OPERATOR, AUDITOR |
| `carriers.manage` | Crear y modificar transportistas, servicios, cobertura y contactos | SUPER_ADMIN, LOGISTICS_ADMIN |
| `shipments.read` (existente) | Consultar envíos, paquetes, despachos y seguimiento | + CUSTOMER_USER (solo lo suyo), CARRIER (solo lo asignado) |
| `shipments.manage` (existente) | Crear envíos, paquetes y despachos; confirmar, cancelar, devolver | SUPER_ADMIN, LOGISTICS_ADMIN, SUPERVISOR, DISPATCH_OPERATOR |
| `shipments.track` | Registrar eventos de seguimiento | SUPER_ADMIN, LOGISTICS_ADMIN, SUPERVISOR, DISPATCH_OPERATOR, CARRIER |

## Usuarios transportistas

- `users.carrier_id` (NULL salvo para usuarios de un transportista). Un usuario no puede ser de cliente y de
  transportista a la vez. Un usuario transportista **no es interno** (`is_internal = false`).
- Solo se le puede asignar el rol `CARRIER` (otro rol → 422 `role_not_allowed_for_carrier_user`); sus permisos
  efectivos se limitan a `shipments.read` y `shipments.track` aunque un rol tenga más.
- Ve únicamente los envíos asignados a su transportista (despachados o posteriores), sin datos de inventario ni
  ubicaciones internas; registra eventos de seguimiento de esos envíos.
- Alta: `POST /users` acepta `carrier_id` (mutuamente excluyente con `customer_id`); inmutable después.

## Transportistas — `/carriers`

`Carrier`: `id, code (^[A-Z0-9][A-Z0-9_-]{1,19}$, único, inmutable), name (razón social), trade_name|null,
tax_id|null (CUIT u otro), email|null, phone|null, address|null, city|null, province|null, country_code (def. AR),
website|null, notes|null, integration_type (MANUAL | API, def. MANUAL), tracking_url_template|null (con
`{tracking}`), is_active, services: Service[], contacts: Contact[], coverage: Coverage[], users_count` + auditoría.

- `Service`: `id, code (único por transportista), name, service_type (STANDARD | EXPRESS | SAME_DAY | FREIGHT |
  PICKUP_POINT), max_weight_kg|null, max_packages|null, is_active`.
- `Contact`: `id, name, role|null, email|null, phone|null, is_primary` (un solo principal).
- `Coverage`: `id, country_code, province|null (null = todo el país), postal_code_from|null, postal_code_to|null,
  service_id|null (null = todos los servicios)`.
- `GET /carriers?q&is_active&province&page&page_size` · `POST /carriers` · `GET/PATCH /carriers/{id}` ·
  `POST /carriers/{id}/disable|enable` (desactivar con envíos `DISPATCHED`/`IN_TRANSIT`/`OUT_FOR_DELIVERY` → 409
  `carrier_has_active_shipments`).
- Sub-recursos: `POST /carriers/{id}/services`, `PATCH /carriers/{id}/services/{service_id}` (sin borrado: `is_active`);
  `POST/PATCH /carriers/{id}/contacts[/{contact_id}]`, `POST /carriers/{id}/contacts/{contact_id}/remove`;
  `PUT /carriers/{id}/coverage` (reemplaza la lista completa).
- `GET /carriers/{id}/covers?country_code&province&postal_code&service_id` → `{covered: bool, matches: Coverage[]}`.
- Códigos: 409 `carrier_code_already_exists`, `carrier_service_code_already_exists`, `carrier_inactive`,
  `carrier_service_inactive`.

## Envíos — `/shipments`

`Shipment`: `id, number ("ENV-000001"), tracking_code (interno, 12 caracteres opacos `TRC` + 9 alfanuméricos sin
ambigüedad, único; no expone datos), external_reference|null (guía del transportista), order_id, order_number,
customer_id, customer_name, warehouse_id, warehouse_code, carrier_id|null, carrier_name|null, carrier_service_id|null,
carrier_service_name|null, status, destination (copia del destino del pedido, editable solo en `PENDING`;
obligatorio en pedidos DISPATCH; en PICKUP = datos de quien retira), dispatch_id|null, dispatch_number|null,
dispatched_at|null, total_weight_kg, packages_count, notes|null, cancelled_reason|null, packages: Package[],
items_summary: [{order_line_id, product_id, product_sku, product_name, quantity}], tracking_url|null` + auditoría.

`status` y transiciones permitidas (cualquier otra → 409 `invalid_shipment_transition`):

| Desde | Hacia | Cómo |
|---|---|---|
| — | `PENDING` (pendiente de despacho) | alta |
| `PENDING` | `READY` (preparado) | `POST /shipments/{id}/mark-ready` (≥ 1 paquete, todos con ítems, peso y transportista asignados) |
| `READY` | `PENDING` | `POST /shipments/{id}/reopen` (si no está en un despacho confirmado) |
| `PENDING`, `READY` | `CANCELLED` | `POST /shipments/{id}/cancel {reason*}` (lo empacado sigue reservado para el pedido) |
| `READY` | `DISPATCHED` | confirmación del despacho que lo contiene |
| `DISPATCHED` | `IN_TRANSIT` | evento de seguimiento |
| `IN_TRANSIT` | `OUT_FOR_DELIVERY` | evento de seguimiento |
| `OUT_FOR_DELIVERY` | `IN_TRANSIT` | evento de seguimiento (vuelve a centro de distribución) |
| `DISPATCHED`, `IN_TRANSIT`, `OUT_FOR_DELIVERY`, `FAILED_DELIVERY` | `RETURNED` | `POST /shipments/{id}/return` |
| `OUT_FOR_DELIVERY` | `DELIVERED`, `FAILED_DELIVERY` | **Etapa 7** (registro de entrega con evidencias) |
| `FAILED_DELIVERY` | `OUT_FOR_DELIVERY` | **Etapa 7** (reprogramación) |

- `GET /shipments?q (número, seguimiento, referencia externa, destinatario)&customer_id&warehouse_id&order_id&carrier_id&status&dispatch_id&date_from&date_to&page&page_size`
- `GET /shipments/by-tracking/{tracking_code}` (mismo control de acceso).
- `POST /orders/{order_id}/shipments` [`shipments.manage`] `{carrier_id, carrier_service_id, destination, notes}` →
  `PENDING`. El pedido debe estar listo para despacho (`dispatch-readiness` ok) o ya `PARTIALLY_SHIPPED`; si no → 409
  `order_not_ready_for_dispatch`. Transportista inactivo → 409 `carrier_inactive`; servicio de otro transportista →
  422; destino fuera de la cobertura → 409 `destination_not_covered` (no aplica a PICKUP).
- `PATCH /shipments/{id}` (solo `PENDING`): `carrier_id, carrier_service_id, destination, external_reference, notes`.
  `external_reference` también editable en `READY` y posteriores (la carga el transportista).

### Paquetes

`Package`: `id, number ("BUL-000001"), shipment_id, package_type (BOX | PALLET | ENVELOPE | BAG | OTHER),
weight_kg (> 0), length_cm|null, width_cm|null, height_cm|null, volume_m3|null (calculado), label|null, items:
[{id, order_line_id, product_id, product_sku, product_name, lot_id|null, lot_code|null, serial_id|null,
serial_number|null, quantity}]`.

- `POST /shipments/{id}/packages` `{package_type*, weight_kg*, length_cm, width_cm, height_cm, label, items*:
  [{order_line_id*, lot_id, serial_id, quantity*}]}` · `PATCH /shipments/{id}/packages/{package_id}` ·
  `POST /shipments/{id}/packages/{package_id}/remove` — solo con el envío en `PENDING` (409 `shipment_not_editable`).
- Lo empacable por línea de pedido = preparado (picked) − ya enviado − empacado en otros envíos no cancelados. Más →
  409 `quantity_exceeds_packable` (`details.packable`). Lote/serie deben existir en la ubicación de despacho reservados
  para esa línea (409 `stock_not_at_dispatch`). Productos con serie: una serie por ítem, cantidad 1. Productos con
  lote: lote obligatorio (422 `tracking_required`).
- Peso del paquete ≤ `max_weight_kg` del servicio si está definido (409 `service_weight_exceeded`); cantidad de
  paquetes ≤ `max_packages` (409 `service_packages_exceeded`), verificado al marcar listo.

## Despachos — `/dispatches`

`Dispatch`: `id, number ("DSP-000001"), warehouse_id, warehouse_code, carrier_id, carrier_name, scheduled_at|null,
status (OPEN | CONFIRMED | CANCELLED), dispatched_at|null, responsible {id, full_name} (operador que confirma),
vehicle_plate|null, driver_name|null, notes|null, shipments: [{id, number, tracking_code, order_number,
customer_name, status, packages_count, total_weight_kg}], total_packages, total_weight_kg, documents: Document[]` +
auditoría.

- Un despacho agrupa envíos `READY` del **mismo depósito y transportista** (puede mezclar clientes: la propiedad está
  en cada envío). Usuarios de cliente no ven despachos (403 `internal_user_required`); ven sus envíos.
- `GET /dispatches?q&warehouse_id&carrier_id&status&date_from&date_to&page&page_size`, `GET /dispatches/{id}`.
- `POST /dispatches` `{warehouse_id*, carrier_id*, scheduled_at, vehicle_plate, driver_name, notes, shipment_ids}` →
  `OPEN`. `POST /dispatches/{id}/shipments {shipment_ids*}` · `POST /dispatches/{id}/shipments/{shipment_id}/remove`
  (solo `OPEN`). Envío no `READY`, de otro depósito o transportista, o ya en otro despacho abierto → 409
  `shipment_not_dispatchable`.
- `POST /dispatches/{id}/confirm` `{dispatched_at (def. ahora, no futura), notes}` → `CONFIRMED`: con ≥ 1 envío; cada
  envío pasa a `DISPATCHED` y, por cada ítem, movimiento `SHIPMENT_OUT` desde la ubicación de despacho (estado
  AVAILABLE, consumiendo la reserva del pedido: baja `reserved_quantity` y la asignación; reserva `CONSUMED` cuando
  llega a cero). Se revalida todo dentro de la transacción (ubicación no bloqueada para salida → 409
  `location_outbound_blocked`; stock reservado suficiente; transportista activo). Las líneas del pedido suman
  `shipped_quantity`; el pedido pasa a `PARTIALLY_SHIPPED` o `SHIPPED` (todo lo preparado enviado). Dos
  confirmaciones simultáneas → una sola.
- `POST /dispatches/{id}/cancel {reason*}` (solo `OPEN`; los envíos quedan `READY`).
- Documentos: `POST /dispatches/{id}/documents` multipart (`file*`, `document_type*` REMITO | GUIA | MANIFIESTO |
  OTRO, `description`; PDF/JPEG/PNG/WEBP ≤ 10 MB, misma validación que adjuntos) · `GET
  /dispatches/{id}/documents/{document_id}/download`. `GET /dispatches/{id}/manifest` → datos para imprimir
  (despacho, transportista, envíos, paquetes, pesos, destinos; sin datos internos de ubicación).

## Seguimiento

`TrackingEvent`: `id, shipment_id, status (estado resultante), event_type (STATUS_CHANGE | NOTE | EXTERNAL_UPDATE),
occurred_at, location_text|null (declarada, nunca "verificada"), notes|null, source (MANUAL | CARRIER_USER |
CARRIER_API | SYSTEM), recorded_by|null, external_event_id|null, created_at`. Inmutable.

- `GET /shipments/{id}/tracking` → `{items}` en orden cronológico (incluye los cambios hechos por el sistema: alta,
  listo, despachado, cancelado, devuelto).
- `POST /shipments/{id}/tracking-events` [`shipments.track`] `{status (IN_TRANSIT | OUT_FOR_DELIVERY) | null (nota),
  occurred_at (def. ahora; no futura ni anterior al despacho), location_text, notes}`. Transición inválida → 409
  `invalid_shipment_transition`. Usuarios transportistas solo sobre sus envíos.

### Integración futura (sin integraciones reales)

- Interfaz `CarrierTrackingAdapter` en `app/modules/shipments/integrations.py` (`parse_webhook(payload) ->
  list[ExternalTrackingUpdate]`) con un único adaptador `generic_json` documentado; sin clientes HTTP a transportistas.
- `POST /integrations/carriers/{carrier_code}/tracking` (sin JWT): solo para transportistas con
  `integration_type = API` y un secreto configurado en la variable de entorno `CARRIER_WEBHOOK_SECRETS`
  (`CODE=secreto,...`); si no hay secreto → 404. Firma `X-Trace-Signature: sha256=<hmac del cuerpo>` (comparación en
  tiempo constante; inválida → 401 `invalid_signature`). Idempotente por `external_event_id` (repetido → 200 sin
  efecto). Cada payload se guarda en Mongo (`integration_logs`) y las actualizaciones válidas se aplican como eventos
  `EXTERNAL_UPDATE` con `source = CARRIER_API`, solo para transiciones permitidas en esta etapa; el resto se registra
  como rechazado. Se responde `{accepted, rejected}`.

## Devoluciones

`POST /shipments/{id}/return` [`shipments.manage`] `{location_id* (SPECIAL RETURNS activa del depósito de origen, no
bloqueada para entrada), reason*, notes}` → `RETURNED`: movimiento `RETURN_IN` por cada ítem hacia esa ubicación en
estado `INSPECTION` (lote/serie conservados), sin volver a la reserva del pedido; las líneas del pedido suman
`returned_quantity`. Lo devuelto se libera después con las operaciones de inventario de la Etapa 4.

## Pedidos (cambios)

- `OrderLine` agrega `shipped_quantity` y `returned_quantity`; `Order.status` agrega `PARTIALLY_SHIPPED` y `SHIPPED`;
  `Order` agrega `shipments: [{id, number, tracking_code, status}]`.
- No se puede cancelar un pedido con envíos despachados (409 `order_has_shipments`); con envíos `PENDING`/`READY` →
  409 `order_has_open_shipments` (cancelarlos primero).
- Reservas de pedido: el detalle de reserva informa `order_id` y `order_number` cuando `reference_type =
  "order_line"`.

## Seed

Ubicación SPECIAL `RETURNS` "DEVOLUCIONES" por depósito (idempotente). Sin transportistas ni envíos de ejemplo.

## Aclaraciones (definidas antes de implementar el backend)

1. Son **9 estados** de envío (los de la tabla de transiciones); no hay un décimo.
2. `PUT /carriers/{id}/coverage` recibe `{"coverage": [Coverage sin id]}` y devuelve el `Carrier` completo.
3. Pesos y dimensiones (`weight_kg`, `total_weight_kg`, `max_weight_kg`, `length_cm`…, `volume_m3`) viajan como string
   decimal (hasta 3 decimales), igual que las cantidades.
4. `GET /dispatches/{id}/manifest` →
   `{dispatch: {number, warehouse_code, scheduled_at, dispatched_at, vehicle_plate, driver_name}, carrier: {code, name},
   shipments: [{number, tracking_code, order_number, customer_name, destination, packages: [{number, package_type,
   weight_kg, items: [{product_sku, product_name, lot_code, serial_number, quantity}]}], total_weight_kg}],
   total_packages, total_weight_kg}`.
5. `GET /auth/me` agrega `carrier: {id, name} | null` (solo usuarios transportistas). Los usuarios transportistas
   tienen `user_type = "external"` y no son internos.
6. `GET /shipments` devuelve el envío completo (con `packages` e `items_summary`).
7. `external_reference` puede editarla quien tenga `shipments.manage` o un usuario transportista con `shipments.track`
   sobre sus envíos.
8. Se admiten eventos de tipo nota (sin cambio de estado) también en `FAILED_DELIVERY`.
9. Filtros extra: `GET /dispatches?q` (número, patente, conductor) y `GET /carriers?province`.
10. Códigos de error nuevos del contrato original más: `shipment_not_ready`, `dispatch_not_open`,
    `dispatch_empty`, `future_date_not_allowed`, `tracking_before_dispatch` (409/422 según corresponda).
