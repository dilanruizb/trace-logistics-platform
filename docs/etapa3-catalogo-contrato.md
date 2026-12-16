# Etapa 3 — Contrato del catálogo (API `/api/v1`)

Contrato acordado antes de paralelizar backend y frontend. Errores con el formato único
`{"error": {"code", "message", "details"}}`. Listados paginados: `Page<T>` =
`{items, page, page_size, total, pages}` con `page` (≥1) y `page_size` (1..100, por defecto 20).
Todos los cuerpos de entrada rechazan campos desconocidos (422 `validation_error`).

## Decisiones de dominio

- **Sin productos generales.** Todo producto pertenece a un cliente (`customer_id` obligatorio).
  El SKU es único por cliente sin distinguir mayúsculas (`UNIQUE (customer_id, upper(sku))`).
- **Categorías generales y por cliente.** `customer_id = null` = categoría general (visible para todos los
  que tengan `products.read`; solo se administra con alcance global). Una subcategoría hereda el ámbito:
  si el padre es de un cliente, la hija debe ser del mismo cliente; una categoría general solo puede colgar
  de otra general. Nombre único entre hermanas del mismo ámbito (sin distinguir mayúsculas). Sin ciclos
  (validado en el servicio y por trigger en PostgreSQL). Profundidad máxima 6.
- **Sin borrado físico** de clientes, categorías, productos, identificadores, lotes ni series: se desactivan.
  Las claves foráneas son `ON DELETE RESTRICT`, así que la base tampoco permite borrar registros con
  operaciones asociadas.
- **Propiedad del producto**: no se cambia con `PATCH`. Solo con `POST /products/{id}/transfer-owner`
  (permiso `products.transfer_owner` con alcance global, motivo obligatorio, auditado). Identificadores,
  lotes y series acompañan al producto en la misma transacción.
- **Producto inactivo**: no admite nuevos identificadores, lotes ni series (409 `product_inactive`).
- **SKU y `tracking_type` inmutables** una vez creados lotes o series (`tracking_type`); el SKU nunca se edita.
- **Identificadores**: únicos por cliente (`UNIQUE (customer_id, value)`), sin importar el tipo. TRACE no genera
  códigos de barras comerciales (EAN/UPC/GTIN): se cargan los existentes y se valida su dígito verificador.
  Solo genera valores **internos** (`INTERNAL`) y **QR** opacos (`TRC-` + 16 caracteres aleatorios base32),
  que no contienen datos del cliente ni del producto.

## Permisos nuevos

| Código | Descripción |
|---|---|
| `products.create` | Crear productos |
| `products.update` | Modificar productos |
| `products.disable` | Desactivar y reactivar productos |
| `products.transfer_owner` | Transferir un producto a otro cliente (procedimiento controlado) |
| `categories.manage` | Crear, modificar y desactivar categorías |
| `identifiers.manage` | Alta y baja de identificadores (códigos de barras, internos, QR) |
| `lots.manage` | Alta y cambio de estado de lotes y números de serie |

Lectura de categorías, productos, identificadores, lotes y series: `products.read`.
Contactos de clientes: lectura con `customers.read`, escritura con `customers.update`.

Asignación a roles de sistema: SUPER_ADMIN y LOGISTICS_ADMIN todos; SUPERVISOR todos menos
`products.transfer_owner`; RECEIVING_OPERATOR `identifiers.manage`, `lots.manage`;
WAREHOUSE_OPERATOR `identifiers.manage`. CUSTOMER_USER, AUDITOR y el resto: solo lectura.

## Auditoría (campos comunes)

Customer, CustomerContact, Category, Product, ProductIdentifier, Lot y Serial devuelven además:
`created_at`, `updated_at`, `created_by` y `updated_by` (`{id, full_name} | null`).
Cada alta, modificación, cambio de estado y transferencia registra un evento en MongoDB (`events`).

## Clientes (extensión de la Etapa 2)

`Customer`:
`id, business_name, trade_name|null, tax_identifier, email|null, phone|null, address|null, city|null,
province|null, country_code (ISO 3166-1 alfa-2, por defecto "AR"), notes|null, is_active` + auditoría.

- `GET /customers?q&is_active&page&page_size` — `q` busca en razón social, nombre comercial y CUIT.
- `POST /customers` — `business_name*, tax_identifier*, trade_name, email, phone, address, city, province,
  country_code, notes`. 409 `tax_identifier_already_exists`.
- `GET /customers/{id}`, `PATCH /customers/{id}` (todo menos `tax_identifier`).
- `POST /customers/{id}/disable` | `/enable` (sin cambios).

`CustomerContact`: `id, customer_id, full_name, position|null, email|null, phone|null, is_primary,
is_active, notes|null` + auditoría. Un solo contacto principal activo por cliente.

- `GET /customers/{id}/contacts?is_active` → `CustomerContact[]` (sin paginar).
- `POST /customers/{id}/contacts` — `full_name*, position, email, phone, is_primary, notes`.
- `PATCH /customers/{id}/contacts/{contact_id}` — los mismos campos + `is_active`.
  Marcar un contacto como principal desmarca al anterior.

## Categorías — `/categories`

`Category`: `id, customer_id|null, customer_name|null, parent_id|null, parent_name|null, name,
description|null, path (string "Padre / Hija"), depth (0 = raíz), is_active, children_count` + auditoría.

- `GET /categories?q&customer_id&scope=all|general|customer&parent_id&root_only&is_active&page&page_size`
  — `customer_id` filtra categorías de ese cliente **y** las generales (salvo `scope`). Orden por `path`.
- `GET /categories/tree?customer_id&is_active` → árbol completo `CategoryNode[]` (`Category` + `children`).
- `POST /categories` — `name*, description, parent_id, customer_id` (externos: forzado a su cliente;
  `customer_id` null = general, requiere alcance global).
- `GET /categories/{id}`, `PATCH /categories/{id}` — `name, description, parent_id` (no cambia el ámbito).
- `POST /categories/{id}/disable` | `/enable`. Desactivar con subcategorías activas → 409
  `category_has_active_children`; reactivar bajo un padre inactivo → 409 `parent_category_inactive`.
- Errores: 409 `category_name_already_exists`, 409 `category_cycle`, 422 `category_scope_mismatch`,
  422 `category_too_deep`.

## Productos — `/products`

`Product`: `id, customer_id, customer_name, sku, name, description|null, brand|null, model|null,
category_id|null, category_name|null, category_path|null, internal_code|null, unit_of_measure,
weight_kg|null, length_cm|null, width_cm|null, height_cm|null, volume_m3|null, tracking_type,
requires_expiration, is_active, identifiers_count, lots_count, serials_count` + auditoría.
Los numéricos viajan como **string decimal** (`"1.250"`) para no perder precisión.

- `unit_of_measure`: `UNIT | BOX | PACK | PALLET | KG | G | L | ML | M | M2 | M3`.
- `tracking_type`: `NONE | LOT | SERIAL`. `requires_expiration` solo con `LOT`.
- `volume_m3`: si se informan largo, ancho y alto se calcula (`l*w*h/1e6`) y no se acepta otro valor;
  si no, puede cargarse a mano. Todos los valores > 0.
- `GET /products?q&customer_id&category_id&include_subcategories&tracking_type&is_active&page&page_size`
  — `q` busca en SKU, nombre, marca, modelo y código interno.
- `POST /products` — `customer_id` (obligatorio para internos; externos forzado), `sku*, name*,
  description, brand, model, category_id, internal_code, unit_of_measure* , weight_kg, length_cm, width_cm,
  height_cm, volume_m3, tracking_type (def. NONE), requires_expiration (def. false)`.
- `GET /products/{id}`, `PATCH /products/{id}` (todo menos `customer_id` y `sku`).
- `POST /products/{id}/disable` | `/enable`.
- `POST /products/{id}/transfer-owner` — `{target_customer_id*, reason* (10..500), category_id}`.
- Errores: 409 `sku_already_exists`, 409 `internal_code_already_exists`, 422 `category_scope_mismatch`,
  409 `category_inactive`, 409 `tracking_type_locked`, 409 `customer_inactive`, 409 `same_owner`.

## Identificadores — `/products/{id}/identifiers` y `/identifiers`

`ProductIdentifier`: `id, product_id, customer_id, identifier_type (BARCODE|INTERNAL|QR),
barcode_format (EAN_13|EAN_8|UPC_A|GTIN_14|CODE_128|CODE_39|OTHER)|null, value, is_primary,
is_active, notes|null` + auditoría.

- `GET /products/{id}/identifiers?is_active`.
- `POST /products/{id}/identifiers` — `identifier_type*`, `barcode_format` (obligatorio si BARCODE),
  `value` (obligatorio en BARCODE; opcional en INTERNAL —si falta se genera—; prohibido en QR, siempre
  se genera), `is_primary`, `notes`. 409 `identifier_already_exists`, 422 `invalid_check_digit`.
- `PATCH /identifiers/{id}` — `is_primary, is_active, notes` (el valor no se edita).
- `GET /identifiers/lookup?code=...&customer_id=` — **búsqueda por código para lectores**: normaliza
  (recorta espacios y caracteres de control) y busca en identificadores, SKU, código interno, lotes y series
  dentro del alcance. Respuesta: `{code, matches: ScanMatch[]}` con
  `ScanMatch = {match_type: identifier|sku|internal_code|lot|serial, product: ProductSummary,
  identifier|null, lot|null, serial|null}`, `ProductSummary = {id, sku, name, customer_id, customer_name,
  is_active, tracking_type}`.

## Lotes — `/lots`

`Lot`: `id, product_id, product_sku, product_name, customer_id, customer_name, lot_code,
manufactured_on|null (YYYY-MM-DD), expires_on|null, is_expired, status (ACTIVE|QUARANTINE|BLOCKED|INACTIVE),
notes|null` + auditoría.

- `GET /lots?q&customer_id&product_id&status&expired&expires_before&page&page_size`.
- `POST /lots` — `product_id*, lot_code*, manufactured_on, expires_on, status (def. ACTIVE), notes`.
  Producto con `tracking_type = LOT`; `expires_on` obligatorio si `requires_expiration`; `expires_on ≥
  manufactured_on`. 409 `lot_already_exists`, 409 `product_not_lot_tracked`.
- `GET /lots/{id}`, `PATCH /lots/{id}` — `manufactured_on, expires_on, status, notes` (no el código).

## Números de serie — `/serials`

`Serial`: `id, product_id, product_sku, product_name, customer_id, customer_name, serial_number,
status (ACTIVE|BLOCKED|INACTIVE), registered_at, notes|null` + auditoría.

- `GET /serials?q&customer_id&product_id&status&page&page_size`.
- `POST /serials` — `product_id*, serial_number*, status (def. ACTIVE), notes`. Producto con
  `tracking_type = SERIAL`. 409 `serial_already_exists`, 409 `product_not_serial_tracked`.
- `GET /serials/{id}`, `PATCH /serials/{id}` — `status, notes`.

## Aislamiento

- Lectura fuera de alcance → 404. Filtro o alta con `customer_id` fuera de alcance → 403
  `customer_scope_violation`. Un usuario externo siempre queda forzado a su propio cliente.
- Las categorías generales son visibles para cualquiera con `products.read`, pero solo se crean o modifican
  con alcance global de `categories.manage`.
