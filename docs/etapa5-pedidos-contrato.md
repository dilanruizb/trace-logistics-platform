# Etapa 5 — Contrato de solicitudes, aprobaciones, pedidos y picking (API `/api/v1`)

Mismo formato de errores, paginación (`Page<T>`), cantidades (string decimal con 3 decimales, enteras para unidades
discretas y series) y auditoría (`created_at, updated_at, created_by, updated_by`) que las Etapas 3 y 4. Entradas con
campos desconocidos → 422. Lectura fuera de alcance → 404; filtro o alta con otro cliente → 403
`customer_scope_violation`; operación interna hecha por un usuario de cliente → 403 `internal_user_required`.

## Flujo

```
Solicitud (SOL) ──submit──▶ aprobación (política) ──aprobada──▶ DISPATCH/PICKUP: Pedido (PED) + reservas
   DRAFT                       0..3 aprobadores                      INBOUND: Orden de recepción (REC, Etapa 4)
                                                                     │
Pedido ──picking──▶ Orden de preparación (PICK) ──confirmación──▶ mercadería en la ubicación DISPATCH, reservada
                                                                     │
                                                         pedido PICKED = listo para despacho (Etapa 6)
```

## Permisos

| Código | Descripción | Roles |
|---|---|---|
| `orders.create` (existente) | Crear, editar, enviar, retirar y cancelar solicitudes | SUPER_ADMIN, LOGISTICS_ADMIN, SUPERVISOR, CUSTOMER_USER |
| `requests.read` | Consultar solicitudes y sus adjuntos | + RECEIVING_OPERATOR, AUDITOR, CUSTOMER_USER |
| `approvals.decide` | Aprobar o rechazar solicitudes | SUPER_ADMIN, LOGISTICS_ADMIN, SUPERVISOR |
| `approvals.manage` | Configurar políticas de aprobación | SUPER_ADMIN, LOGISTICS_ADMIN |
| `orders.read` | Consultar pedidos, su historial y disponibilidad | + SUPERVISOR, WAREHOUSE_OPERATOR, PICKER, DISPATCH_OPERATOR, AUDITOR, CUSTOMER_USER |
| `orders.manage` | Reasignar stock, cerrar faltantes y cancelar pedidos | SUPER_ADMIN, LOGISTICS_ADMIN, SUPERVISOR |
| `picking.read` | Consultar órdenes de preparación | SUPER_ADMIN, LOGISTICS_ADMIN, SUPERVISOR, WAREHOUSE_OPERATOR, PICKER, DISPATCH_OPERATOR, AUDITOR |
| `picking.manage` | Crear, asignar y cancelar órdenes de preparación | SUPER_ADMIN, LOGISTICS_ADMIN, SUPERVISOR |
| `picking.execute` | Iniciar y confirmar la preparación | SUPER_ADMIN, LOGISTICS_ADMIN, SUPERVISOR, WAREHOUSE_OPERATOR, PICKER |

Los usuarios de cliente crean y gestionan solicitudes de su cliente y consultan sus solicitudes y pedidos
(cantidades y estado). No aprueban, no ven órdenes de preparación ni operan pedidos, aunque tengan los permisos.

## Solicitudes — `/requests`

`OperationRequest`: `id, number ("SOL-000001"), customer_id, customer_name, request_type (DISPATCH | PICKUP | INBOUND),
warehouse_id, warehouse_code, priority (LOW | NORMAL | HIGH | URGENT), required_date|null, status, version,
requested_by {id, full_name}, submitted_at|null, destination|null, supplier_name|null, notes|null,
lines: [{id, product_id, product_sku, product_name, unit_of_measure, tracking_type, lot_id|null, lot_code|null,
quantity, notes|null}], attachments: Attachment[], approvals: Approval[], required_approvals, self_approval_allowed,
order_id|null, order_number|null, receipt_order_id|null, receipt_order_number|null, cancelled_reason|null,
rejection_reason|null` + auditoría.

- `request_type`: `DISPATCH` (despacho a una dirección), `PICKUP` (retiro en el depósito), `INBOUND` (ingreso de
  mercadería; al aprobarse genera una orden de recepción de la Etapa 4).
- `destination` (obligatorio en DISPATCH, prohibido en INBOUND, opcional en PICKUP como datos de quien retira):
  `{recipient_name*, address* (DISPATCH), city, province, postal_code, country_code (def. "AR"), phone, email}`.
- `supplier_name` obligatorio solo en INBOUND.
- Líneas: productos activos del cliente, sin repetir producto+lote, cantidad > 0 (enteras según unidad/serie);
  `lot_id` opcional (lote pedido explícitamente; debe ser del producto). 1..200 líneas.
- `status`: `DRAFT → SUBMITTED → APPROVED → CONVERTED` · `REJECTED` · `CANCELLED`.
  - Solo `DRAFT` es editable (`PATCH` cabecera y líneas completas). Cada edición incrementa `version`.
  - `POST /requests/{id}/submit` → `SUBMITTED` (valida todo de nuevo). Si la política no exige aprobación, se aprueba
    y convierte en la misma transacción (registro de aprobación del sistema, `decision = AUTO_APPROVED`).
  - `POST /requests/{id}/withdraw` `{reason*}`: de `SUBMITTED` a `DRAFT`; las aprobaciones de esa versión dejan de
    contar (quedan en el historial). Solo el solicitante o quien tenga `orders.create` sobre el cliente.
  - `POST /requests/{id}/cancel` `{reason*}`: desde `DRAFT` o `SUBMITTED`. Una solicitud `APPROVED/CONVERTED`
    no se cancela acá: se cancela su pedido u orden de recepción.
  - Una solicitud aprobada es **inmutable**: cualquier PATCH → 409 `request_not_editable`.
- `GET /requests?q&customer_id&warehouse_id&request_type&status&priority&requested_by_me&date_from&date_to&page&page_size`
  (más nuevas primero) · `POST /requests` (crea en `DRAFT`; externos: cliente forzado) · `GET/PATCH /requests/{id}`.
- Adjuntos: `POST /requests/{id}/attachments` (multipart `file*`, `description`; solo en `DRAFT` o `SUBMITTED`;
  PDF, JPEG, PNG, WEBP, ≤ 10 MB, misma validación de extensión, MIME y firma que las evidencias) ·
  `GET /requests/{id}/attachments/{attachment_id}/download`. `Attachment`: `id, file_name, content_type,
  size_bytes, sha256, description|null, uploaded_at, uploaded_by`.

## Aprobaciones

`Approval`: `id, request_id, request_version, approver {id, full_name}|null (null = sistema), decision (APPROVED |
REJECTED | AUTO_APPROVED), notes|null, rejection_reason|null, decided_at, counts (bool: es de la versión vigente)`.

- `GET /approvals/pending?customer_id&warehouse_id&request_type&priority&page&page_size` — solicitudes `SUBMITTED`
  que el usuario puede decidir (tiene `approvals.decide` sobre el cliente, no es el solicitante salvo que la
  política lo permita, y no decidió ya esa versión).
- `POST /requests/{id}/approve` `{notes, lines: [{line_id, approved_quantity}]?}` — `approved_quantity` ≤ pedida
  (≥ 0; omitida = pedida; todas en 0 → 422, para eso está rechazar). Las cantidades aprobadas se toman del **último**
  aprobador. Con las aprobaciones requeridas completas: la solicitud pasa a `APPROVED` y se convierte (pedido o
  orden de recepción) **en la misma transacción**; si falla la conversión no queda nada.
- `POST /requests/{id}/reject` `{rejection_reason* (5..500), notes}` → `REJECTED` (terminal).
- Reglas: solicitud no `SUBMITTED` → 409 `request_not_pending`; mismo aprobador dos veces en la versión → 409
  `approval_already_recorded`; solicitante aprobando con `allow_self_approval = false` → 403
  `self_approval_not_allowed`; usuario de cliente → 403 `internal_user_required`. Dos aprobaciones concurrentes
  se serializan (bloqueo de la solicitud): nunca se convierte dos veces.

### Políticas — `/approval-policies` [`approvals.manage`; lectura con `approvals.decide`]

`ApprovalPolicy`: `id, customer_id|null (null = por defecto), request_type|null (null = todos), requires_approval,
required_approvals (1..3), allow_self_approval, is_active` + auditoría.

- Se aplica la más específica activa: cliente+tipo → cliente → tipo → global. Sin ninguna: requiere 1 aprobación,
  sin autoaprobación. La migración crea la global por defecto con esos valores.
- Única activa por (cliente, tipo) → 409 `approval_policy_already_exists`.
- `GET /approval-policies`, `POST`, `PATCH /approval-policies/{id}`, `POST /{id}/disable|enable`. La política se
  **congela** en la solicitud al enviarla (`required_approvals`, `self_approval_allowed`): cambiarla no afecta a
  solicitudes ya enviadas.

## Disponibilidad — `/availability` [`orders.read`]

`GET /availability?customer_id*&warehouse_id*&product_ids=a,b&lot_id` → por producto: `{product_id, product_sku,
product_name, unit_of_measure, available_quantity, excluded_outbound_blocked, excluded_expired,
excluded_not_active_lot, lots: [{lot_id, lot_code, expires_on, available_quantity}]}`. "Disponible" = AVAILABLE no
reservado, en ubicaciones activas y no bloqueadas para salida, de lotes ACTIVE no vencidos (igual que las reservas
FEFO de la Etapa 4). Usuarios de cliente: solo su cliente.

## Pedidos — `/orders`

`Order`: `id, number ("PED-000001"), request_id, request_number, customer_id, customer_name, order_type (DISPATCH |
PICKUP), warehouse_id, warehouse_code, priority, required_date|null, destination|null, status, notes|null,
lines: OrderLine[], picking_orders: [{id, number, status}], ready_for_dispatch (bool), cancelled_reason|null`
+ auditoría.

`OrderLine`: `id, product_id, product_sku, product_name, unit_of_measure, tracking_type, lot_id|null (pedido),
requested_quantity, approved_quantity, reserved_quantity (reservado activo aún sin preparar), picked_quantity,
short_quantity (faltante aceptado), pending_quantity (approved − picked − short), reservation_id|null`.

`status`:
- `BACKORDERED` (aprobado sin nada reservado), `PARTIALLY_RESERVED`, `RESERVED` (todo lo pendiente reservado),
- `IN_PICKING` (con orden de preparación abierta), `PARTIALLY_PICKED` (preparado parcial, resto pendiente),
- `PICKED` (todo lo aprobado preparado o cerrado como faltante, con algo preparado) → `ready_for_dispatch = true`,
- `CANCELLED`. Todo pedido con todo cerrado como faltante y nada preparado pasa a `CANCELLED`.

Al crearse (aprobación), cada línea reserva lo que haya disponible (FEFO, respetando `lot_id`, sin ubicaciones
bloqueadas para salida, lotes vencidos ni inactivos). **Se admiten reservas parciales**: lo no reservado queda
como faltante pendiente (backorder). Las reservas son las de la Etapa 4 (`reference_type = "order_line"`,
`reference_id = <id de línea>`), una ACTIVE por línea; reasignar amplía la misma reserva.

- `GET /orders?q&customer_id&warehouse_id&status&order_type&priority&date_from&date_to&page&page_size`,
  `GET /orders/{id}`.
- `GET /orders/{id}/history` → `[{id, event_type, from_status|null, to_status|null, actor|null, notes|null,
  data, created_at}]` (tabla `order_events` en PostgreSQL, inmutable).
- `POST /orders/{id}/allocate` [`orders.manage`] — intenta reservar lo pendiente sin reservar de cada línea
  (amplía la reserva). Devuelve el pedido. Producto inactivo → la línea no se reserva y se informa en
  `details.skipped`.
- `POST /orders/{id}/close-short` [`orders.manage`] `{reason*, lines: [{line_id, quantity}]?}` — acepta como
  faltante lo pendiente sin reservar (por línea, o todo si se omite): libera nada reservado ni preparado.
- `POST /orders/{id}/cancel` [`orders.manage`] `{reason*}` — libera reservas de todo lo no preparado; con órdenes de
  preparación abiertas → 409 `order_has_open_picking`. Lo ya preparado queda en la ubicación de despacho, liberado
  (AVAILABLE) y registrado en el historial. Pedido `PICKED` también se puede cancelar (antes del despacho).
- `GET /orders/{id}/dispatch-readiness` → `{ready, checks: [{code, ok, message}]}` (pedido no cancelado, `PICKED`,
  sin preparaciones abiertas, sin diferencias de picking sin revisar, todo lo preparado sigue reservado en la
  ubicación de despacho). La Etapa 6 solo despacha pedidos con `ready = true`.

## Picking — `/picking-orders`

`PickingOrder`: `id, number ("PICK-000001"), order_id, order_number, customer_id, customer_name, warehouse_id,
warehouse_code, staging_location_id, staging_location_code, status (PENDING | IN_PROGRESS | COMPLETED |
CANCELLED), assigned_to {id, full_name}|null, started_at|null, completed_at|null, cancelled_reason|null,
lines: PickingLine[]` + auditoría.

`PickingLine`: `id, order_line_id, product_id, product_sku, product_name, lot_id|null, lot_code|null,
lot_expires_on|null, serial_id|null, serial_number|null, from_location_id, from_location_code (ubicación sugerida =
la de la asignación de la reserva), quantity_to_pick, picked_quantity, short_quantity, status (PENDING | PICKED |
SHORT | PARTIAL | CANCELLED), difference_reason|null (NOT_FOUND | DAMAGED | WRONG_QUANTITY | OTHER),
difference_notes|null, picked_by|null, picked_at|null, sequence`.

- `POST /orders/{id}/picking-orders` [`picking.manage`] `{staging_location_id* (SPECIAL DISPATCH activa del
  depósito, no bloqueada para entrada), assigned_to_id, line_ids?}` → una línea de picking por asignación de
  reserva de lo reservado y no preparado (ordenadas por ubicación para el recorrido). Sin nada reservado pendiente
  → 409 `nothing_to_pick`. Lo ya incluido en otra preparación abierta no se repite.
- `POST /picking-orders/{id}/assign` [`picking.manage`] `{assigned_to_id*}` (usuario interno activo con
  `picking.execute` sobre el cliente).
- `POST /picking-orders/{id}/start` [`picking.execute`] — `PENDING → IN_PROGRESS`; si está asignada a otro → 403
  `picking_assigned_to_other` (supervisores con `picking.manage` pueden).
- `POST /picking-orders/{id}/lines/{line_id}/confirm` [`picking.execute`] `{picked_quantity* (0..quantity_to_pick),
  lot_id, serial_id, from_location_id, difference_reason, difference_notes}`:
  - Lote, serie y ubicación deben coincidir con los sugeridos (si se envían) → 409 `picking_mismatch`.
  - Lo recogido se mueve (`RELOCATION`, referencia `picking_order`) de la ubicación sugerida a la de despacho, **con
    su reserva** (la asignación pasa al saldo de destino). La línea del pedido suma `picked_quantity`.
  - Si `picked_quantity < quantity_to_pick`: `difference_reason` obligatorio (422). Lo no recogido se libera de la
    reserva y pasa a `BLOCKED` en la ubicación de origen (`STATUS_CHANGE`, motivo de la diferencia) para que no se
    vuelva a reservar hasta revisarlo; queda una diferencia de picking registrada (`PickingDifference`) y la línea
    del pedido vuelve a tener pendiente sin reservar (se puede reasignar o cerrar como faltante).
  - Línea ya confirmada → 409 `picking_line_already_confirmed`. Preparación no `IN_PROGRESS` → 409
    `picking_not_in_progress`.
- `POST /picking-orders/{id}/complete` [`picking.execute`] — todas las líneas confirmadas → `COMPLETED`; si no →
  409 `picking_lines_pending`.
- `POST /picking-orders/{id}/cancel` [`picking.manage`] `{reason*}` — solo líneas pendientes: quedan `CANCELLED` y lo
  suyo sigue reservado en su ubicación (se puede volver a preparar). Lo ya recogido queda en despacho. Completada →
  409 `picking_not_cancellable`.
- `GET /picking-orders?q&customer_id&warehouse_id&status&assigned_to_me&order_id&page&page_size`,
  `GET /picking-orders/{id}`.
- `GET /picking-differences?customer_id&warehouse_id&order_id&reviewed&page&page_size` y
  `POST /picking-differences/{id}/review` [`orders.manage`] `{notes*}` (la revisa un supervisor; la existencia
  bloqueada se corrige con las operaciones de inventario de la Etapa 4). `PickingDifference`: `id, picking_order_id,
  picking_number, order_id, order_number, product, lot, serial, location, expected_quantity, picked_quantity,
  missing_quantity, reason, notes, reported_by, reported_at, reviewed, reviewed_by, reviewed_at, review_notes`.

## Reglas transversales

- Cada acción es una sola transacción: solicitud, aprobación, pedido, reservas, movimientos e historial juntos.
- Bloqueos en orden estable: solicitud → pedido → líneas → reservas → ubicaciones → saldos.
- Eventos de auditoría (Mongo, después del commit): `request.*`, `approval.*`, `order.*`, `picking.*`.
- Numeración por secuencias (`SOL-`, `PED-`, `PICK-`, `DPK-` diferencias) como en la Etapa 4.

## Aclaraciones (definidas antes de implementar el backend)

1. **Depósitos para solicitudes:** `GET /requests/warehouse-options` [`orders.create` o `requests.read`] →
   `[{id, code, name, city}]` de depósitos activos (sin ubicaciones ni configuración). Lo usan también los usuarios
   de cliente.
2. **Envoltorios:** `GET /availability` → `{items: [...]}`; `GET /orders/{id}/history` → `{items: [...]}`;
   `GET /approval-policies?customer_id&request_type&is_active&page&page_size` → `Page<ApprovalPolicy>`.
3. `ApprovalPolicy` incluye `customer_name|null`. `customer_id` y `request_type` no cambian después del alta
   (PATCH solo `requires_approval`, `required_approvals`, `allow_self_approval`).
4. `PATCH /requests/{id}` acepta `destination: null` y `supplier_name: null`; la validación por tipo se hace sobre el
   resultado final.
5. `PickingDifference` usa campos planos: `product_id, product_sku, product_name, lot_id|null, lot_code|null,
   serial_id|null, serial_number|null, location_id, location_code`. `GET /picking-differences` exige `picking.read`
   (solo internos).
6. `POST /orders/{id}/allocate` responde el `Order` con un campo extra `skipped: [{line_id, code, message}]`
   (vacío si no se omitió nada).
7. `OrderLine` incluye `lot_code|null`; `PickingLine` incluye `unit_of_measure`.
8. Candidatos para asignar: `GET /picking-orders/{id}/assignable-users` [`picking.manage`] → `[{id, full_name}]`
   (internos activos con `picking.execute` sobre el cliente).
9. `GET /orders/{id}/dispatch-readiness` es solo para internos (403 `internal_user_required` a clientes).
10. Filtros booleanos (`requested_by_me`, `assigned_to_me`, `reviewed`, `is_active`) se envían como `true`/`false`.
11. SUPERVISOR tiene también `requests.read` (necesario para aprobar).
12. Usuarios de cliente: `GET /orders/{id}/history` les muestra los eventos de preparación (`picking_*`) solo con tipo,
    estados y fecha (sin `data`, notas ni operador).
13. Códigos agregados en la implementación: `invalid_staging_location`, `invalid_assignee` (422);
    `picking_not_open`, `picking_not_pending`, `reservation_changed`, `difference_already_reviewed`,
    `picking_line_already_open`, `order_cancelled`, `nothing_to_close`, `request_not_draft`,
    `request_not_cancellable`, `request_already_converted`, `reservation_managed_by_order` (409);
    `approved_exceeds_requested`, `nothing_approved` (422). `/availability` informa además
    `excluded_dispatch_staging`.
