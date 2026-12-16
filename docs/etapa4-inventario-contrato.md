# Etapa 4 — Contrato de depósitos, recepciones e inventario (API `/api/v1`)

Mismo formato de errores y de paginación que la Etapa 3 (`Page<T>`, `page`, `page_size` ≤ 100). Entradas con
campos desconocidos → 422. Campos de auditoría `created_at, updated_at, created_by, updated_by` (`{id, full_name}`)
donde se indica "+ auditoría". **Cantidades** viajan como string decimal con hasta 3 decimales (`"12.000"`);
para unidades discretas (`UNIT, BOX, PACK, PALLET`) y productos con serie deben ser enteras (422 si no).

## Modelo de existencias

Cada saldo (`InventoryBalance`) es una fila por **cliente + producto + ubicación + lote + serie + estado**:

| `stock_status` | Significado | Cuenta como existencia física |
|---|---|---|
| `AVAILABLE` | Utilizable. Tiene además `reserved_quantity` (≤ `quantity`) | Sí |
| `BLOCKED` | Bloqueada (daños, bloqueo manual) | Sí |
| `INSPECTION` | En inspección (sobrantes, no esperados, controles) | Sí |
| `IN_TRANSIT` | En tránsito hacia la ubicación de la fila (transferencia despachada) | **No** |

- **Física** = AVAILABLE + BLOCKED + INSPECTION. **Disponible** = AVAILABLE − reservado. En tránsito no suma a la física
  de ningún depósito: no hay duplicación.
- Restricciones en PostgreSQL: cantidades ≥ 0, `reserved ≤ quantity`, reservado solo en AVAILABLE, una serie con
  cantidad ≤ 1 y en una sola fila con existencia (índice único parcial).
- Toda variación de saldo ocurre en la **misma transacción** que su movimiento, con bloqueo de filas
  (`SELECT … FOR UPDATE`, orden estable para evitar deadlocks).

## Permisos nuevos

| Código | Descripción |
|---|---|
| `warehouses.read` | Consultar depósitos y ubicaciones |
| `warehouses.manage` | Crear y modificar depósitos y ubicaciones |
| `receipts.read` | Consultar órdenes de recepción, recepciones y discrepancias |
| `discrepancies.resolve` | Resolver discrepancias de recepción |
| `inventory.adjust` | Registrar ajustes de inventario |
| `inventory.reserve` | Crear, liberar y consumir reservas |

Existentes que se usan: `inventory.read` (saldos y movimientos), `inventory.move` (cambio de ubicación, bloqueo,
desbloqueo, liberación de inspección, transferencias, egresos, reversiones), `receipts.create` (órdenes de recepción
y registro de recepciones).

Asignación: SUPER_ADMIN y LOGISTICS_ADMIN todos; SUPERVISOR todos; RECEIVING_OPERATOR `warehouses.read`,
`receipts.read`; WAREHOUSE_OPERATOR `warehouses.read`, `receipts.read`; PICKER y DISPATCH_OPERATOR
`warehouses.read`; AUDITOR `warehouses.read`, `receipts.read`; CUSTOMER_USER `receipts.read` (solo lo suyo).

## Depósitos — `/warehouses`

`Warehouse`: `id, code, name, address|null, city|null, province|null, country_code, is_active,
settings {allow_negative?: never, default_receiving_location_id|null, notes|null}, locations_count` + auditoría.

- `GET /warehouses?q&is_active&page&page_size` · `POST /warehouses` (`code*` `^[A-Z0-9][A-Z0-9_-]{1,19}$`, se pasa a
  mayúsculas, único; `name*`, `address`, `city`, `province`, `country_code`, `settings`) · `GET/PATCH /warehouses/{id}`
  (el código no cambia) · `POST /warehouses/{id}/disable|enable` (desactivar con existencia física → 409
  `warehouse_has_stock`).

## Ubicaciones — `/locations`

`Location`: `id, warehouse_id, warehouse_code, parent_id|null, location_type, special_purpose|null, code, full_code
("DEP1/A/01/03"), name|null, is_storable, customer_id|null, customer_name|null (ubicación dedicada),
max_units|null, max_weight_kg|null, max_volume_m3|null, is_blocked, is_active, children_count` + auditoría.

- `location_type`: `ZONE` (sector), `AISLE` (pasillo), `SHELF` (estantería), `RACK`, `LEVEL` (nivel),
  `POSITION` (posición), `SPECIAL` (ubicación especial). Jerarquía: un hijo siempre tiene un tipo de nivel mayor que
  su padre (ZONE < AISLE < SHELF/RACK < LEVEL < POSITION); SPECIAL cuelga del depósito o de un ZONE.
- `special_purpose` (solo SPECIAL, obligatorio): `RECEIVING`, `INSPECTION`, `QUARANTINE`, `DAMAGED`, `DISPATCH`,
  `RETURNS`.
- `is_storable`: POSITION y SPECIAL son siempre almacenables; el resto no (no admiten existencias).
- `GET /locations?warehouse_id&parent_id&location_type&special_purpose&storable_only&customer_id&q&is_active&page&page_size`
- `GET /warehouses/{id}/locations/tree` → árbol `LocationNode[]`.
- `POST /locations` — `warehouse_id*, parent_id, location_type*, special_purpose, code*` (`^[A-Z0-9][A-Z0-9_-]{0,19}$`,
  único entre hermanas), `name, customer_id, max_units, max_weight_kg, max_volume_m3`.
- `GET/PATCH /locations/{id}` (`name, customer_id, max_*, is_blocked`), `POST /locations/{id}/disable|enable`
  (desactivar con existencia o con hijas activas → 409).
- Reglas al ingresar mercadería en una ubicación: activa, no bloqueada (`location_blocked`), almacenable
  (`location_not_storable`), dedicada al mismo cliente si tiene `customer_id` (`location_customer_mismatch`),
  capacidad (`location_capacity_exceeded`: unidades, peso y volumen según los datos del producto).

## Órdenes de recepción — `/receipt-orders`

`ReceiptOrder`: `id, number ("REC-000001"), customer_id, customer_name, warehouse_id, warehouse_code,
supplier_name, supplier_reference|null, expected_date|null, status, notes|null, lines: ReceiptOrderLine[],
receipts_count, open_discrepancies_count` + auditoría.
`status`: `OPEN` → `PARTIALLY_RECEIVED` → `RECEIVED` (todo lo esperado) · `CLOSED` (cerrada con faltantes) ·
`CANCELLED` (sin recepciones).

`ReceiptOrderLine`: `id, product_id, product_sku, product_name, tracking_type, expected_quantity,
received_quantity (buena + dañada + sobrante), accepted_quantity (a disponible), damaged_quantity,
overage_quantity, pending_quantity (max(esperada − aceptada − dañada, 0)), notes|null`.

- `GET /receipt-orders?q&customer_id&warehouse_id&status&page&page_size`
- `POST /receipt-orders` — `customer_id` (externos: forzado; internos: obligatorio), `warehouse_id*`,
  `supplier_name*`, `supplier_reference`, `expected_date`, `notes`, `lines*: [{product_id*, expected_quantity*,
  notes}]` (productos activos del cliente, sin repetir).
- `GET /receipt-orders/{id}`, `PATCH /receipt-orders/{id}` (solo `OPEN` sin recepciones: datos de cabecera).
- `POST /receipt-orders/{id}/cancel` (sin recepciones) · `POST /receipt-orders/{id}/close` `{reason*}` → registra
  discrepancias `SHORTAGE` por lo pendiente y pasa a `CLOSED`.

## Recepciones — `/receipt-orders/{id}/receipts` y `/receipts`

Registrar una recepción confirma la mercadería **en ese momento** (crea movimientos `RECEIPT`).

`Receipt`: `id, number ("RCP-000001"), receipt_order_id, receipt_order_number, customer_id, customer_name,
warehouse_id, location_id, location_code, received_at, received_by {id, full_name}, notes|null,
lines: ReceiptLine[], evidences: Evidence[], discrepancies: Discrepancy[]` + auditoría.

`ReceiptLine`: `id, order_line_id|null, product_id, product_sku, product_name, lot_id|null, lot_code|null,
serial_ids: string[], serial_numbers: string[], quantity (buena), damaged_quantity, accepted_quantity,
overage_quantity, location_id, notes|null`.

- `POST /receipt-orders/{id}/receipts` — `{location_id* (almacenable del depósito de la orden), received_at
  (def. ahora), notes, lines*: [{order_line_id | product_id, quantity* (≥0), damaged_quantity (def. 0),
  lot_code, manufactured_on, expires_on, serial_numbers: string[], location_id (opcional, pisa la de cabecera),
  notes}]}`. Por línea:
  - Lo bueno hasta completar lo esperado → `AVAILABLE` en la ubicación.
  - Lo bueno que excede lo esperado (**sobrante**) → `INSPECTION` + discrepancia `OVERAGE`.
  - Lo dañado → `BLOCKED` + discrepancia `DAMAGED`.
  - Producto no incluido en la orden (`product_id` sin `order_line_id`) → todo a `INSPECTION` + discrepancia
    `UNEXPECTED_PRODUCT`.
  - Lote: obligatorio si el producto es `LOT` (se busca por código o se crea; vencimiento obligatorio si el producto lo
    exige). Serie: `serial_numbers` obligatorio si es `SERIAL`, uno por unidad (buenas + dañadas; las dañadas son las
    últimas de la lista); se crean si no existen; una serie con existencia → 409 `serial_in_stock`.
  - Orden `CLOSED`/`CANCELLED`/`RECEIVED` → 409 `receipt_order_not_open` (RECEIVED admite recepción solo de
    no esperados y sobrantes? **No**: hay que reabrir con otra orden).
- `GET /receipts?q&customer_id&warehouse_id&receipt_order_id&page&page_size`, `GET /receipts/{id}`.

### Evidencias

`Evidence`: `id, receipt_id, file_name, content_type, size_bytes, sha256, description|null, uploaded_at,
uploaded_by {id, full_name}`.

- `POST /receipts/{id}/evidences` — `multipart/form-data` con `file*` y `description`. Tipos: JPEG, PNG, WEBP, PDF
  (se valida extensión, MIME declarado y firma del contenido); máximo 10 MB (413 `file_too_large`, 415
  `unsupported_file_type`).
- `GET /receipts/{id}/evidences/{evidence_id}/download` → el archivo (`Content-Disposition: attachment`), con el
  mismo control de acceso que la recepción. No hay borrado de evidencias.

## Discrepancias — `/discrepancies`

`Discrepancy`: `id, number ("DIF-000001"), receipt_order_id, receipt_order_number, receipt_id|null,
receipt_number|null, customer_id, customer_name, warehouse_id, product_id, product_sku, product_name,
lot_id|null, lot_code|null, serial_id|null, serial_number|null, discrepancy_type (SHORTAGE|OVERAGE|DAMAGED|
UNEXPECTED_PRODUCT), quantity, held_status (INSPECTION|BLOCKED|null), location_id|null, location_code|null,
status (OPEN|RESOLVED), resolution|null, resolution_notes|null, resolved_at|null, resolved_by|null, created_at`.

- `GET /discrepancies?customer_id&warehouse_id&receipt_order_id&status&discrepancy_type&page&page_size`
- `POST /discrepancies/{id}/resolve` — `{resolution*, notes* (5..500)}`:
  - Con mercadería retenida (OVERAGE, DAMAGED, UNEXPECTED_PRODUCT): `RELEASE_TO_AVAILABLE` (movimiento
    `STATUS_CHANGE` a AVAILABLE), `KEEP_BLOCKED` (de INSPECTION pasa a BLOCKED; de BLOCKED queda igual),
    `RETURN_TO_SUPPLIER` y `WRITE_OFF` (movimiento `ISSUE` desde el estado retenido).
  - SHORTAGE: solo `ACCEPT_SHORTAGE` (sin movimiento).
  - Ya resuelta → 409 `discrepancy_already_resolved`.

## Saldos — `/inventory`

`InventoryBalance`: `id, customer_id, customer_name, product_id, product_sku, product_name, unit_of_measure,
warehouse_id, warehouse_code, location_id, location_code (full_code), lot_id|null, lot_code|null,
lot_expires_on|null, serial_id|null, serial_number|null, stock_status, quantity, reserved_quantity,
available_quantity (AVAILABLE: quantity − reserved; resto "0.000"), updated_at`.

- `GET /inventory/balances?customer_id&warehouse_id&location_id&product_id&lot_id&serial_id&stock_status&q&include_zero=false&page&page_size`
- `GET /inventory/summary?customer_id&warehouse_id&product_id&q&page&page_size` → por cliente + producto + depósito:
  `{customer_id, customer_name, product_id, product_sku, product_name, unit_of_measure, warehouse_id,
  warehouse_code, physical_quantity, available_quantity, reserved_quantity, blocked_quantity,
  inspection_quantity, in_transit_quantity}`.

## Movimientos — `/inventory/movements` (inmutables)

`InventoryMovement`: `id, number ("MOV-000001"), movement_type, customer_id, customer_name, product_id,
product_sku, product_name, lot_id|null, lot_code|null, serial_id|null, serial_number|null, quantity,
from_location_id|null, from_location_code|null, from_status|null, to_location_id|null, to_location_code|null,
to_status|null, reason|null, reference_type|null, reference_id|null, reference_number|null,
reverses_movement_id|null, reversed_by_movement_id|null, created_at, created_by`.

`movement_type`: `RECEIPT` (ingreso), `ISSUE` (egreso), `ADJUSTMENT` (ajuste + o −), `RELOCATION` (cambio de
ubicación), `STATUS_CHANGE` (bloqueo, desbloqueo, inspección), `TRANSFER_OUT`, `TRANSFER_IN`, `REVERSAL`
(compensatorio).

- `GET /inventory/movements?customer_id&warehouse_id&location_id&product_id&lot_id&serial_id&movement_type&reference_type&reference_id&date_from&date_to&page&page_size`
  (más nuevos primero) · `GET /inventory/movements/{id}`.
- PostgreSQL rechaza `UPDATE`/`DELETE` sobre movimientos. Corrección: `POST /inventory/movements/{id}/reverse`
  `{reason*}` → movimiento `REVERSAL` con origen y destino invertidos (requiere que la existencia siga ahí; una sola
  reversión por movimiento; no se revierte un REVERSAL ni movimientos de transferencias o recepciones —estos se
  corrigen con ajustes—). 409 `movement_already_reversed`, `movement_not_reversible`, `insufficient_stock`.

### Operaciones (todas devuelven `InventoryMovement[]` creados)

Clave de saldo en el cuerpo: `customer_id` (internos; externos no operan), `product_id*`, `lot_id`, `serial_id`,
`location_id*`. Producto `LOT` exige `lot_id`; `SERIAL` exige `serial_id` y cantidad 1.

- `POST /inventory/relocations` [`inventory.move`] — `{…clave, to_location_id*, quantity*, stock_status (def.
  AVAILABLE), reason}`: misma ubicación origen/destino → 422; mismo depósito obligatorio (entre depósitos:
  transferencia). Respeta lo reservado.
- `POST /inventory/status-changes` [`inventory.move`] — `{…clave, quantity*, from_status*, to_status*, reason*}`.
  Pares válidos: AVAILABLE→BLOCKED (bloqueo), BLOCKED→AVAILABLE (desbloqueo), AVAILABLE→INSPECTION,
  INSPECTION→AVAILABLE (liberación), INSPECTION→BLOCKED.
- `POST /inventory/issues` [`inventory.move`] — `{…clave, quantity*, stock_status (def. AVAILABLE), reason*}`
  (egreso; lo reservado no se puede egresar salvo consumiendo la reserva).
- `POST /inventory/adjustments` [`inventory.adjust`] — `{…clave, stock_status (AVAILABLE|BLOCKED|INSPECTION),
  quantity_delta* (≠0, con signo), reason* (5..500)}`.
- Errores comunes: 409 `insufficient_stock` (`details.available`), `product_inactive` (ingresos y reservas),
  `lot_mismatch`, 422 `tracking_required`, más los de ubicación.

## Transferencias entre depósitos — `/inventory/transfers`

`Transfer`: `id, number ("TRF-000001"), customer_id, customer_name, from_warehouse_id, from_warehouse_code,
to_warehouse_id, to_warehouse_code, to_location_id, to_location_code, status (IN_TRANSIT|RECEIVED|CANCELLED),
notes|null, dispatched_at, dispatched_by, received_at|null, received_by|null, lines: [{id, product_id,
product_sku, product_name, lot_id|null, lot_code|null, serial_id|null, serial_number|null, from_location_id,
from_location_code, quantity}]` + auditoría.

- `POST /inventory/transfers` [`inventory.move`] — `{customer_id, to_location_id* (otro depósito), notes,
  lines*: [{product_id*, lot_id, serial_id, from_location_id*, quantity*}]}` → despacha: `TRANSFER_OUT`
  AVAILABLE(origen) → IN_TRANSIT(destino). Todas las ubicaciones de origen en un mismo depósito.
- `POST /inventory/transfers/{id}/receive` — `{location_id (def. to_location_id, del depósito destino)}` →
  `TRANSFER_IN` IN_TRANSIT → AVAILABLE. `POST /inventory/transfers/{id}/cancel` `{reason*}` (solo IN_TRANSIT) →
  vuelve a las ubicaciones de origen (`TRANSFER_IN` hacia el origen).
- `GET /inventory/transfers?customer_id&warehouse_id&status&page&page_size`, `GET /inventory/transfers/{id}`.

## Reservas — `/inventory/reservations`

`Reservation`: `id, number ("RES-000001"), customer_id, customer_name, product_id, product_sku, product_name,
warehouse_id, warehouse_code, lot_id|null, lot_code|null, quantity, status (ACTIVE|RELEASED|CONSUMED),
reference_type, reference_id, notes|null, allocations: [{balance_id, location_id, location_code, lot_id|null,
lot_code|null, serial_id|null, serial_number|null, quantity}], released_at|null, consumed_at|null` + auditoría.

- `POST /inventory/reservations` [`inventory.reserve`] — `{customer_id, product_id*, warehouse_id*, quantity*,
  lot_id, reference_type* (^[a-z_]{2,30}$, p. ej. "manual", "order"), reference_id* (≤64), notes}`. Asigna existencia
  AVAILABLE no reservada por FEFO (vencimiento más próximo, lotes ACTIVE no vencidos). Sin stock suficiente → 409
  `insufficient_stock` (no hay reservas parciales). Una reserva ACTIVE por `(reference_type, reference_id,
  product_id, warehouse_id)` → 409 `reservation_already_exists` (también bajo concurrencia).
- `POST /inventory/reservations/{id}/release` `{reason}` · `POST /inventory/reservations/{id}/consume` `{reason}` →
  egresa lo reservado (`ISSUE` con referencia a la reserva).
- `GET /inventory/reservations?customer_id&warehouse_id&product_id&status&reference_type&reference_id&page&page_size`, `GET /inventory/reservations/{id}`.

## Aislamiento

Igual que la Etapa 3: lectura fuera de alcance → 404; filtro o alta con otro cliente → 403
`customer_scope_violation`. Los usuarios de cliente solo leen (recepciones, discrepancias, saldos, movimientos,
reservas y transferencias propias); no ven ni administran depósitos ni ubicaciones.

## Reglas y códigos agregados durante la implementación

- **Mercadería retenida por discrepancias:** la cantidad retenida por discrepancias `OPEN` (OVERAGE, DAMAGED,
  UNEXPECTED_PRODUCT) en un saldo no se puede mover, cambiar de estado, egresar, ajustar a la baja, transferir ni
  revertir por las operaciones genéricas: solo sale con la resolución de la discrepancia. Operable = cantidad −
  reservado − retenido. Exceso → 409 `stock_held_by_discrepancy` (`details.held`, `operable`, `requested`).
- **Validación de ingreso única** para recepción, reubicación, ajuste positivo, despacho y recepción de
  transferencia, cancelación de transferencia, reversión y liberación de discrepancia: depósito activo
  (`warehouse_inactive`), ubicación activa, almacenable, no bloqueada, dedicada al mismo cliente (propia o del ancestro
  dedicado más cercano) y capacidad (`details.measure`, `limit`, `current`, `incoming`; lo en tránsito no ocupa
  capacidad). Si la cancelación de una transferencia no puede volver al origen → 409 y la transferencia sigue
  `IN_TRANSIT`.
- **Recepción:** lote existente no `ACTIVE` → 409 `lot_not_active`; serie existente no `ACTIVE` → 409
  `serial_not_active`; lote existente con otras fechas → 409 `lot_mismatch`; `received_at` futura → 422.
- **Usuarios de cliente:** depósitos y ubicaciones → 403 aunque tengan el permiso; operaciones de inventario,
  reservas, transferencias, registrar recepciones, cerrar órdenes, subir evidencias y resolver discrepancias → 403.
  Con `receipts.create` pueden crear, editar y cancelar órdenes de su propio cliente.
- **Catálogo:** `POST /products/{id}/transfer-owner` con órdenes, recepciones, saldos, movimientos o reservas → 409
  `product_has_operations`.
- Códigos duplicados: `warehouse_code_already_exists`, `location_code_already_exists` (campo `code`); jerarquía
  inválida → 422 `invalid_location_hierarchy`; concurrencia no resoluble (deadlock/serialización) → 409
  `concurrency_conflict`.
- Consistencia: `flask inventory check` compara cada saldo con la suma de sus movimientos (sale con código 1 si hay
  diferencias).

## Decisiones del responsable (2026-12-16) — cambios sobre lo anterior

1. **Transferencia de propietario** con operaciones históricas → 409 `product_has_operations` (se mantiene).
2. **Usuarios de cliente**: consultan, crean, editan y cancelan solo órdenes de recepción de su propio cliente.
   No registran recepciones, no operan inventario, no reservan, no resuelven discrepancias ni suben evidencias
   (403 `internal_user_required`). Todo validado en el backend.
3. **Dañados**: cuentan como recibidos para completar la orden e ingresan `BLOCKED` con su discrepancia `DAMAGED`. La
   discrepancia se resuelve con independencia del estado de la orden (abierta, recibida o cerrada).
4. **Lotes y series no activos**: la recepción en un lote `BLOCKED`/`QUARANTINE`/`INACTIVE` → 409 `lot_not_active`; serie
   no `ACTIVE` → 409 `serial_not_active`. Pasar un lote de `BLOCKED`/`QUARANTINE` a `ACTIVE` (o una serie de `BLOCKED`
   a `ACTIVE`) es una **reactivación**: requiere usuario interno con el permiso nuevo `lots.release` (SUPER_ADMIN,
   LOGISTICS_ADMIN, SUPERVISOR; no RECEIVING_OPERATOR) y `status_reason` (5..500) en el PATCH; sin permiso → 403,
   sin motivo → 422. Se audita como evento `lot.reactivated` / `serial.reactivated` (estado anterior, motivo, usuario).
   Salir de un estado de retención hacia `INACTIVE` sigue las mismas reglas (para que no se pueda evitar pasando por
   inactivo); moverse entre `BLOCKED` y `QUARANTINE` no las requiere.
5. **Bloqueo de ubicaciones por sentido**: `is_blocked` se reemplaza por `inbound_blocked` (no admite ingresos:
   409 `location_inbound_blocked`) y `outbound_blocked` (no admite salidas: 409 `location_outbound_blocked`).
   - Una ubicación bloqueada para salida **no aporta existencia a reservas** (FEFO la saltea; si lo restante no alcanza
     → 409 `insufficient_stock` con `details.outbound_blocked`), no permite consumir asignaciones que estén en ella,
     egresos genéricos (`/inventory/issues`) ni despachos de transferencias desde ella.
   - Una ubicación bloqueada **solo para entrada** sí se usa para reservas y salidas.
   - Reubicaciones internas y cambios de estado no son salidas; las resoluciones de discrepancias y las reversiones son
     correcciones y tampoco se bloquean por `outbound_blocked`.
   - `PATCH /locations/{id}` acepta `inbound_blocked`, `outbound_blocked`; cada cambio se audita
     (`location.block_changed`).
6. **Idempotencia de recepciones**: `POST /receipt-orders/{id}/receipts` exige el encabezado `Idempotency-Key`
   (`^[A-Za-z0-9_-]{8,64}$`; sin él → 428 `idempotency_key_required`, mal formado → 422 `invalid_idempotency_key`).
   La clave es única por cliente. Misma clave y mismo cuerpo (hash SHA-256 del cuerpo normalizado + orden) → 200 con la
   recepción original y encabezado `Idempotent-Replayed: true`, sin nuevos movimientos. Misma clave con otro cuerpo u
   otra orden → 409 `idempotency_key_conflict`. Dos envíos simultáneos con la misma clave → una sola recepción.
7. Atomicidad: cada operación es una sola transacción (saldos, movimientos, discrepancias, reservas y estado de la
   orden); si algo falla no queda nada parcial. Los eventos de auditoría se registran después del commit.
