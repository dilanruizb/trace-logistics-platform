# Etapa 10 — Portal de clientes, reportes e indicadores (contrato)

Contrato compartido por database-engineer, backend-developer, frontend-developer y qa-engineer.
Sin dependencias nuevas: el XLSX se genera con `zipfile` + XML escrito a mano (`app/modules/reports/exporters.py`).

## 1. Principios
- Solo datos reales de PostgreSQL. Si no hay muestra, el indicador devuelve `value: null`, `available: false` (nunca 0 ni estimaciones).
- Aislamiento: el usuario externo siempre queda forzado a su `customer_id`; `customer_id` ajeno → 403 `customer_scope_violation`.
- Toda consulta pasa por el servicio con filtro de cliente; parámetros siempre enlazados (sin SQL concatenado).

## 2. Permisos
- `reports.read` (existente): ver reportes, indicadores y portal.
- `reports.export` (NUEVO, migración): exportar CSV/XLSX. Se asigna a los mismos roles que hoy tienen `reports.read` salvo los de solo lectura interna que el DB agent considere (documentar). Catálogo 56 → 57.
- Reportes con `audience: internal` devuelven 403 `internal_user_required` a usuarios externos.

## 3. Base de datos
Tabla append-only `report_exports` (trigger `trace_append_only()`): `id`, `user_id` FK, `customer_id` NULL (cliente forzado/solicitado), `report_code`, `format` (csv|xlsx), `filters` jsonb, `row_count`, `created_at`. Auditada por el trigger genérico de audit_log. Índices solo los medidos como necesarios.

## 4. Filtros (query string, todos opcionales)
`date_from`, `date_to` (ISO date, inclusivo; from ≤ to, rango máx. 366 días → 422 `invalid_date_range`), `customer_id`, `warehouse_id`, `product_id`, `status`, `carrier_id`, `operation_type`. Un filtro no aplicable a un reporte se ignora y se informa en `filters_ignored`.

## 5. Endpoints (`/api/v1`)
| Método | Ruta | Permiso |
|---|---|---|
| GET | `/reports` | reports.read — catálogo `[{code,name,description,audience,filters:[...],columns:[...]}]` filtrado por audiencia |
| GET | `/reports/{code}` | reports.read — `{code,name,columns:[{key,label,type}],rows,total,page,page_size,summary,filters_applied,filters_ignored,generated_at}`; `page`, `page_size` (≤200) |
| GET | `/reports/{code}/export?format=csv\|xlsx` | reports.export — archivo; > `EXPORT_MAX_ROWS` (50000) → 422 `export_too_large`; registra en `report_exports` + evento Mongo |
| GET | `/indicators` | reports.read — lista de indicadores (ver §7) |
| GET | `/portal/overview` | reports.read, externo (internos con `customer_id` explícito) — conteos reales |
| GET | `/portal/documents` | reports.read — documentos descargables paginados |
| GET | `/portal/documents/{kind}/{id}/download` | reports.read — descarga con control de alcance |

Códigos de reporte: `stock_by_customer`, `stock_by_warehouse`, `stock_by_product`, `blocked_stock`, `inspection_stock`, `receipts`, `discrepancies`, `pending_orders`, `prepared_orders`, `shipments_in_transit`, `deliveries`, `failed_deliveries`, `incidents`, `operational_times` (este último y `stock_by_customer` son `internal`; el resto `both`).

## 6. Exportación
- CSV UTF-8 con BOM, separador `,`, protección contra inyección de fórmulas (celdas de texto que empiezan con `= + - @ \t \r` se prefijan con `'`).
- XLSX válido (`[Content_Types].xml`, `_rels`, `xl/workbook.xml`, `xl/worksheets/sheet1.xml`, strings inline, mismo saneamiento).
- Cabeceras `Content-Disposition: attachment; filename=<code>_<fecha>.<ext>`, `Cache-Control: no-store`.

## 7. Indicadores (`/indicators`)
Cada ítem: `{code,name,value,unit,formula,numerator,denominator,sample_size,period:{date_from,date_to},available,basis,note}`.
| code | Fórmula | Unidad |
|---|---|---|
| `avg_receipt_time` | promedio(completada_en − creada_en) de recepciones COMPLETED en el período | horas |
| `avg_picking_time` | promedio(completado − creado) de órdenes de picking COMPLETED | horas |
| `avg_dispatch_time` | promedio(dispatched_at del envío − momento en que el pedido quedó preparado) | horas |
| `avg_delivery_time` | promedio(entregado − dispatched_at) de envíos DELIVERED | horas |
| `delivery_success_rate` | DELIVERED / (DELIVERED + RETURNED) de envíos finalizados en el período | % |
| `partial_delivery_rate` | envíos con ≥1 intento PARTIAL (no anulado) / envíos con ≥1 intento | % |
| `incidents_by_period` | conteo de incidencias creadas en el período, `breakdown` por tipo | cantidad |
| `inventory_accuracy` | 1 − (|ajustes ADJUSTMENT| en unidades / existencias movidas) — **proxy** basada en ajustes registrados, NO en conteos físicos; `note` lo aclara | % |
Los tiempos usan las columnas de fecha reales existentes (el backend verifica cuáles; si falta un hito, ese indicador queda `available:false` con `note` explicando el dato faltante).

## 8. Portal
`/portal/overview`: `{stock:{on_hand,available,reserved,blocked,inspection}, open_orders, shipments_in_transit, recent_deliveries[5], open_incidents, generated_at}`.
`/portal/documents`: `kind` ∈ `request_attachment|receipt_evidence|delivery_evidence|incident_evidence`; evidencias anuladas excluidas; documentos de despacho excluidos (un despacho puede mezclar clientes). Descarga fuera de alcance → 404.

## 9. Frontend
Rutas `/reportes` (catálogo → visor con filtros, tabla paginada, botones CSV/XLSX según `reports.export`), `/indicadores` (tarjetas KPI + gráficos SVG propios, sin librería nueva; muestran «Sin datos suficientes» cuando `available=false` y la fórmula en detalle), `/portal` (resumen y documentos; entrada de menú para usuarios externos). Menú «Reportes» del placeholder pasa a funcionar. Tipos en `src/types/reports.ts`, hooks en `src/features/reports/`. Sin datos ficticios.

## 10. Pruebas
Cálculos exactos sobre fixtures conocidos, filtros, contenido CSV/XLSX (XLSX leído con zipfile), inyección de fórmulas, límite de exportación, permisos por rol, aislamiento A/B, `report_exports`, medición de tiempos (sin umbrales frágiles), e2e `tests/e2e/specs/reports.spec.ts`. Actualizar conteos de permisos (56 → 57).
