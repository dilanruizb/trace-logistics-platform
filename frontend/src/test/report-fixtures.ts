import type {
  Indicator,
  PortalDocument,
  PortalOverview,
  ReportCatalogItem,
  ReportResult,
} from "@/types/reports"

export const RECEIPT_COLUMNS = [
  { key: "number", label: "Recepción", type: "string" },
  { key: "received_at", label: "Recibida", type: "datetime" },
  { key: "line_count", label: "Líneas", type: "integer" },
  { key: "received_quantity", label: "Cantidad recibida", type: "decimal" },
]

export function makeCatalogItem(overrides: Partial<ReportCatalogItem> = {}): ReportCatalogItem {
  return {
    code: "receipts",
    name: "Recepciones",
    description: "Recepciones confirmadas del período.",
    audience: "both",
    filters: ["date_from", "date_to", "customer_id", "warehouse_id", "product_id", "status"],
    columns: RECEIPT_COLUMNS,
    ...overrides,
  }
}

export const CATALOG: ReportCatalogItem[] = [
  makeCatalogItem({
    code: "stock_by_customer",
    name: "Stock por cliente",
    description: "Existencias actuales agrupadas por cliente.",
    audience: "internal",
    filters: ["customer_id"],
  }),
  makeCatalogItem(),
  makeCatalogItem({
    code: "shipments_in_transit",
    name: "Envíos en tránsito",
    description: "Envíos despachados que aún no fueron entregados.",
    filters: ["date_from", "date_to", "carrier_id", "operation_type"],
  }),
]

export function makeReport(overrides: Partial<ReportResult> = {}): ReportResult {
  return {
    code: "receipts",
    name: "Recepciones",
    columns: RECEIPT_COLUMNS,
    rows: [
      {
        number: "RCP-000001",
        received_at: "2026-03-01T10:00:00+00:00",
        line_count: 2,
        received_quantity: "10.000",
      },
      {
        number: "RCP-000002",
        received_at: "2026-03-02T11:30:00+00:00",
        line_count: 1,
        received_quantity: "4.500",
      },
    ],
    total: 2,
    page: 1,
    page_size: 25,
    summary: { total_rows: 2, received_quantity_total: "14.500" },
    filters_applied: {},
    filters_ignored: [],
    generated_at: "2026-03-10T12:00:00+00:00",
    ...overrides,
  }
}

export function makeIndicator(overrides: Partial<Indicator> = {}): Indicator {
  return {
    code: "avg_picking_time",
    name: "Tiempo promedio de preparación",
    value: 5,
    unit: "horas",
    formula: "promedio(completado - creado) de órdenes de picking COMPLETED",
    numerator: 35,
    denominator: 7,
    sample_size: 7,
    period: { date_from: "2026-03-01", date_to: "2026-03-31" },
    available: true,
    basis: "picking_orders.created_at -> picking_orders.completed_at",
    note: null,
    ...overrides,
  }
}

export const INDICATORS: Indicator[] = [
  makeIndicator(),
  makeIndicator({
    code: "avg_delivery_time",
    name: "Tiempo promedio de entrega",
    value: null,
    numerator: null,
    denominator: null,
    sample_size: 0,
    available: false,
    formula: "promedio(entregado - despachado) de envíos DELIVERED",
    note: "Sin datos suficientes en el período seleccionado.",
  }),
  makeIndicator({
    code: "delivery_success_rate",
    name: "Tasa de entregas exitosas",
    value: 75,
    unit: "%",
    numerator: 3,
    denominator: 4,
    sample_size: 4,
    formula: "DELIVERED / (DELIVERED + RETURNED) * 100",
  }),
  makeIndicator({
    code: "incidents_by_period",
    name: "Incidencias del período",
    value: 4,
    unit: "cantidad",
    numerator: 4,
    denominator: null,
    sample_size: 4,
    formula: "conteo de incidencias creadas en el período",
    breakdown: { Faltantes: 3, Demora: 1 },
  }),
]

export function makeOverview(overrides: Partial<PortalOverview> = {}): PortalOverview {
  return {
    stock: { on_hand: 30, available: 8, reserved: 6, blocked: 3, inspection: 13 },
    open_orders: 1,
    shipments_in_transit: 2,
    recent_deliveries: [
      {
        shipment_number: "ENV-000001",
        result: "DELIVERED",
        receiver_name: "Juan Pérez",
        carrier: null,
      },
    ],
    open_incidents: 3,
    generated_at: "2026-03-10T12:00:00+00:00",
    ...overrides,
  }
}

export function makePortalDocument(overrides: Partial<PortalDocument> = {}): PortalDocument {
  return {
    kind: "receipt_evidence",
    id: "d0000000-0000-4000-8000-000000000001",
    file_name: "remito.pdf",
    content_type: "application/pdf",
    size_bytes: 2048,
    created_at: "2026-03-05T09:00:00+00:00",
    reference: "RCP-000001",
    ...overrides,
  }
}
