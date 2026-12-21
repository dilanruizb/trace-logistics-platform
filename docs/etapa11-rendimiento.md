# Etapa 11 - Evaluación de rendimiento

Alcance de la especificación: evaluar consultas lentas, índices, paginación, carga de reportes, consultas de
inventario, uso de memoria, tamaño de archivos y concurrencia, y optimizar **únicamente** cuando haya problemas medibles.

**Resultado: no se encontró ningún problema medible que justifique un índice nuevo. No se agregó ninguna migración**
(la cabeza de Alembic sigue siendo `b3c7d1e9f402`).

## Entorno y limitaciones (leer antes de los números)

- Máquina de desarrollo, PostgreSQL 16 (alpine) en Docker con configuración por defecto (`shared_buffers=128MB`,
  `work_mem=4MB`, 2 workers paralelos por consulta). Base temporal `trace_perf` (876 MB), creada, migrada con
  `flask db upgrade` y **eliminada al terminar**. No se tocaron `trace` ni `trace_test`.
- **Las mediciones se hicieron mientras corría en paralelo la suite pytest completa** (load average del host
  ~2,9-3,0 durante las corridas). Los tiempos están inflados y son ruidosos (variaciones de +-30 % entre corridas
  consecutivas); sirven para órdenes de magnitud y comparaciones, no como valores absolutos de producción.
- Tiempos "API" = mediana de 3 llamadas tras una de calentamiento, con el test client de Flask contra
  `trace_perf` (incluye autenticación JWT, permisos, consultas y serialización; no incluye red ni gunicorn).
  "Plan ms" = `EXPLAIN (ANALYZE, BUFFERS)` de la sentencia SQL más lenta de la petición. "Q" = cantidad de
  sentencias SQL de la petición.
- Un solo cliente por vez: **la concurrencia (carga simultánea de usuarios) no se midió**. La corrección bajo
  concurrencia (bloqueos de fila, `CHECK`/`UNIQUE`) está cubierta por las pruebas de las etapas de inventario.
- Datos sintéticos (scripts en `/tmp`, fuera del repositorio): distribución uniforme, sin sesgo por cliente
  grande ni por producto "caliente". Los planes reales con datos sesgados pueden diferir.

## Volumen sembrado

5 clientes, 20.005 productos (+20.002 identificadores, 4.000 lotes), 200.000 saldos (50.000 `BLOCKED`, 4.000
`INSPECTION`), 300.000 movimientos, 10.000 recepciones (30.000 líneas), 20.000 pedidos (80.000 líneas, 32.000
eventos), 30.000 envíos (60.000 ítems, 39.000 eventos de tracking), 21.000 intentos de entrega, 20.000 incidencias,
50.000 notificaciones (+53.000 entregas por canal) y 50.000 filas de outbox (2.000 pendientes), 100.062 filas de
`audit_log`, 300 despachos, 10 transportistas, 418 ubicaciones.

Cómo se sembró: `flask seed demo` para usuarios/roles/almacenes y luego `INSERT ... SELECT generate_series` por
`psql` con `SET session_replication_role = replica` (desactiva FKs y triggers de usuario durante la carga masiva;
los `CHECK` y `UNIQUE` siguen activos). Consecuencias: (a) los **triggers de auditoría no se dispararon**, así
que `audit_log` se insertó directamente con la misma forma de datos (entidad, evento, cliente, actor, `changes`),
pero su cadena de hashes (`prev_hash`/`row_hash`) es sintética y **no verifica** con `audit verify` (no se midió
la verificación de integridad); (b) no se sembraron tablas que no intervienen en las consultas medidas:
picking, reservas, transferencias, series, aprobaciones, evidencias, `delivery_attempt_items`. Por eso la
trazabilidad de producto está **subestimada** (esas ramas devuelven vacío).

## Resultados

Umbral de decisión: > ~500 ms en listados paginados, o Seq Scan sobre tabla grande sin justificación.
"Seq Scan justificado" = `count(*)`/agregado sobre toda la tabla, `ILIKE '%...%'` (no indexable con btree) o
ordenamiento por columnas de tablas unidas.

| Consulta (endpoint) | Filas totales | API ms | Plan ms | Q | Plan | Veredicto |
|---|---|---|---|---|---|---|
| Saldos, pág. 1 (50) | 200.000 | 117 | 105 | 12 | Seq Scan paralelo + top-N (orden por SKU/ubicación, columnas de joins) | OK |
| Saldos, pág. 400 | 200.000 | 213 | 168 | 12 | idem; OFFSET profundo | OK |
| Saldos por cliente | 40.000 | 79 | 35 | 12 | idem | OK |
| Saldos por producto | 10 | 16 | 0,2 | 12 | `ix_inventory_balances_customer_product_warehouse` | OK |
| Saldos `stock_status=BLOCKED` | 50.000 | 75 | 37 | 12 | Seq Scan paralelo | OK |
| Saldos `q=` SKU / texto | 10 / 40.000 | 249 / 264 | 131 / 150 | 12 | Seq Scan + `ILIKE '%q%'` sobre 5 tablas (no indexable con btree) | OK (< 300 ms); ver notas |
| Resumen de inventario (`/inventory/summary`), sin filtro | 40.000 grupos | 669 | 524 | 6 | Agregado global de 200.000 saldos con sort en disco (`work_mem` 4 MB) | Lento solo sin filtros; ver análisis |
| Producto por SKU exacto | 1 | 53 | 19 | 7 | Seq Scan sobre `products` (20k) por `ILIKE`; el `uq_products_customer_sku` no se usa con `%q%` | OK |
| Producto `q=` prefijo / nombre | 100 / 4.000 | 55 / 36 | 21 / 18 | 7 | idem | OK |
| Productos, listado | 20.005 | 17 | 3,7 | 9 | índice | OK |
| Búsqueda por código de barras (`/identifiers/lookup`) | 2 | 21 | 4 | 10 | `uq_product_identifiers_customer_value` | OK |
| Búsqueda por SKU (lookup) | 2 | 18 | 5,6 | 9 | `uq_products_customer_sku` | OK |
| Movimientos, pág. 1 | 300.000 | 102 | 94 | 15 | Seq Scan paralelo + top-N (orden incluye `length(number)`) | OK; ver notas |
| Movimientos, pág. 2000 | 300.000 | 227 | 226 | 15 | idem; OFFSET profundo | OK |
| Movimientos por producto | 15 | 21 | 0,2 | 13 | `ix_inventory_movements_customer_product_created` | OK |
| Movimientos cliente + fechas | 5.033 | 28 | 0,1 | 13 | `ix_inventory_movements_customer_created` | OK |
| Movimientos por tipo (`ISSUE`) | 90.000 | 106 | 46 | 13 | Seq Scan paralelo (selectividad 30 %: correcto) | OK |
| Movimientos por referencia | 60 | 17 | 0,1 | 13 | `ix_inventory_movements_reference` | OK |
| Reporte `stock_by_product`, sin filtro | 20.000 grupos | 961 | 629 | 7 | Seq Scan de 200k saldos + sort externo en disco + GroupAggregate (2 pasadas: página y totales) | Lento solo sin filtros; ver análisis |
| Reporte `stock_by_product`, un cliente | 4.000 grupos | 228 | 118 | 7 | idem sobre 40k saldos | OK |
| Reporte `receipts` / con rango de un mes | 10.000 / 837 | 205 / 52 | 110 / 13 | 8 | Seq Scan `receipts` (10k) | OK |
| Reporte `deliveries` / con rango | 15.000 / 1.284 | 98 / 63 | 54 / 12 | 7 | Seq Scan `delivery_attempts` (21k) | OK |
| Reporte `operational_times` / con rango | 21.000 / 1.814 | 328 / 86 | 312 / 34 | 8 | Seq Scan `shipments` (30k) + subconsultas laterales por envío | OK |
| Reporte `blocked_stock` | 50.000 | 232 | 99 | 7 | Seq Scan saldos | OK |
| Reportes `pending_orders`, `shipments_in_transit`, `incidents` | 6.000 / 12.000 / 20.000 | 119 / 99 / 54 | 52 / 24 / 23 | 7-8 | Seq Scan (tablas de 20-30k, filtro poco selectivo) | OK |
| Indicadores (todos) / un cliente + rango | - | 146 / 97 | 34 / 25 | 14 | Seq Scan `inventory_movements` (indicador de exactitud) | OK |
| Resumen de portal (`/portal/overview`) | - | 42 | 21 | 9 | OK | OK |
| Pedidos, pág. 1 / pág. 300 | 20.000 | 162 / 209 | 14 / 27 | 103 / 88 | Seq Scan (orden + count) | OK en latencia; **N+1** (ver notas) |
| Pedidos cliente + estado | 2.000 | 103 | 0,9 | 33 | `ix_orders_customer_status` | OK |
| Envíos, pág. 1 | 30.000 | 94 | 16 | 28 | Seq Scan (count + orden) | OK |
| Envíos cliente + estado | 3.000 | 70 | 0,4 | 26 | `ix_shipments_customer_status` | OK |
| Envíos `delivery_state=pending` | 6.000 | 69 | 21 | 28 | Seq Scan `shipment_items` (60k) en subconsulta | OK |
| Envíos `q=` (ILIKE) | 132 | 110 | 27 | 28 | Seq Scan `ILIKE` | OK |
| Incidencias, pág. 1 / abiertas | 20.000 / 17.143 | 137 / 90 | 56 / 48 | 30 | Seq Scan (orden + count) | OK |
| Notificaciones, bandeja | 19.000 | 22 | 22 | 6 | `ix_notifications_user_created` + hash join con entregas | OK |
| Notificaciones no leídas / contador | 3.801 | 16 / 12 | 11 / 10 | 5-6 | `ix_notifications_user_unread` + Seq Scan en `notification_deliveries` (53k) | OK |
| Outbox pendiente (`fan_out_batch`, 100 filas) | 2.000 pendientes de 50.000 | - | 2,4 | 1 | `ix_notification_outbox_unprocessed` (índice parcial) | OK |
| Entregas de correo pendientes (`_claim`) | 3.000 | - | 0,5 | 1 | `ix_notification_deliveries_pending` (parcial) | OK |
| Auditoría, listado pág. 1 | 100.082 | 16 | 10 | 6 | `ix_audit_log_occurred_at` | OK |
| Auditoría cliente + fechas | 1.359 | 16 | 3,6 | 6 | `ix_audit_log_customer_occurred` | OK |
| Auditoría `entity_type` + `event_type` | 20.000 | 23 | 6 | 6 | índice | OK |
| Auditoría historial de un producto | 2 | 7 | 0,1 | 6 | `ix_audit_log_entity` | OK |
| Auditoría búsqueda `q=` (ILIKE) | - | 122 | 47 | 6 | Seq Scan `audit_log` (100k), `ILIKE` | OK |
| Trazabilidad de producto (3 productos) | 18-37 eventos | 22-28 | 0,5-0,7 | 11 | índices por `product_id` | OK (subestimada, ver límites) |
| Trazabilidad `search` | 1 | 75 | 21 | 12 | Seq Scan `ILIKE` en productos/identificadores | OK |
| Portal cliente: saldos / reporte stock / pedidos / envíos | 40k / 4k / 4k / 6k | 71 / 167 / 68 / 48 | 36 / 99 / 0,6 / 0,1 | 8-34 | filtro por `customer_id` con índice | OK |

### Exportaciones (un solo proceso por medición; memoria = RSS pico del proceso menos el RSS antes de exportar)

| Reporte / formato | Filas | Tiempo | Tamaño | RSS adicional (pico) | Pico Python (tracemalloc) |
|---|---|---|---|---|---|
| `blocked_stock` CSV (**límite de 50.000**) | 50.000 | 615 ms | 6,4 MB | +63 MB | 53 MB |
| `blocked_stock` XLSX | 50.000 | 1.054 ms | 1,7 MB | +123 MB | 109 MB |
| `stock_by_product` CSV | 20.000 | 766 ms | 2,0 MB | +33 MB | 27 MB |
| `operational_times` CSV | 21.000 | 490 ms | 3,5 MB | +33 MB | 28 MB |
| `receipts` CSV | 10.000 | 227 ms | 1,3 MB | +16 MB | 14 MB |

(Los tiempos de la columna "Tiempo" son sin `tracemalloc`; con él se ralentizan 2-4x.) El export materializa todas las
filas y el archivo en memoria: costo ~1 KB/fila en CSV y ~2,5 KB/fila en XLSX, acotado por `EXPORT_MAX_ROWS=50000`
(se rechaza con 422 `export_too_large` por encima). Dentro del límite no es un problema medible.

## Análisis de los dos casos por encima de 500 ms

`/inventory/summary` y el reporte `stock_by_product` **sin ningún filtro** (vista global interna sobre 200.000 saldos)
tardan 0,7-1,0 s bajo carga. El plan es un agregado completo de la tabla: Seq Scan justificado (se leen todas las
filas), con ordenamiento externo en disco por `work_mem=4MB`. Con un cliente (el caso del portal y de la
mayoría de las consultas operativas) bajan a 130-230 ms.

Se probó un índice de cobertura `(customer_id, product_id, warehouse_id) INCLUDE (stock_status, quantity,
reserved_quantity)` sobre `inventory_balances` (A/B con 3 corridas cada una, con `VACUUM ANALYZE`): resumen
~430-530 ms con índice vs ~650-920 ms sin él; `stock_by_product` ~630-930 ms vs ~1.030-1.080 ms. La mejora (~35 %)
no lleva ninguno de los dos por debajo de 500 ms de forma sostenida y el índice **se descartó**, porque:
(1) incluye `quantity` y `reserved_quantity`, que cambian en cada movimiento, así que cada `UPDATE` de saldo dejaría
de ser HOT y mantendría un índice más sobre la tabla más caliente de escritura; (2) el problema aparece solo en la
consulta global sin filtros, no en listados paginados filtrados; (3) la spec pide optimizar solo con problemas medibles
y aquí el costo/beneficio es desfavorable. Subir `work_mem` a 32 MB (evita el sort en disco) dio ~25 % de mejora
sin tocar el esquema; es una decisión de operación, no se cambió.

## Observaciones sin acción en esta etapa

- **N+1 en listados de pedidos (103 sentencias por página de 50), envíos (28), incidencias (30)**: son relaciones
  cargadas de forma perezosa por fila. La latencia sigue siendo < 210 ms con 20-30k filas, pero crece lineal con
  `page_size`; conviene `selectinload`/`joinedload` en los servicios (trabajo de `backend-developer`; no es un problema
  de índices ni de modelo).
- Las búsquedas `q=` usan `ILIKE '%q%'` (Seq Scan). Con este volumen cuestan 50-260 ms. Si el catálogo o el
  historial crecen un orden de magnitud, la solución sería `pg_trgm` + índice GIN (requiere extensión: decisión de
  arquitectura/infraestructura, no se aplicó).
- El orden de movimientos incluye `length(number)` (orden natural de números), lo que impide usar
  `ix_*_created` en listados sin filtro de cliente/producto: hoy 100 ms con 300.000 filas, escala linealmente.
  Los filtros habituales (cliente, producto, fechas, referencia) sí usan índice (< 30 ms).
- El total (`count(*)`) de listados sin filtro recorre la tabla (50-100 ms a 200-300k filas). Aceptable ahora.
- El login cuesta 165-900 ms (argon2, intencional).
- Pendiente de medir en un entorno dedicado y sin la suite en paralelo: concurrencia de usuarios, planes con datos
  sesgados, verificación de integridad de auditoría (`audit verify`) sobre una cadena real, y trazabilidad con
  picking/reservas/entregas pobladas.
