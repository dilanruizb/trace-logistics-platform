/**
 * Contratos de reportes, indicadores y portal (`/api/v1/reports`, `/indicators`, `/portal`).
 * Forma según docs/etapa10-reportes-contrato.md (§4-§8).
 */
import type { PageParams } from "@/types/api"

export type ReportAudience = "internal" | "both"
export type ExportFormat = "csv" | "xlsx"

/** Filtros del contrato (§4). */
export const REPORT_FILTER_KEYS = [
  "date_from",
  "date_to",
  "customer_id",
  "warehouse_id",
  "product_id",
  "status",
  "carrier_id",
  "operation_type",
] as const
export type ReportFilterKey = (typeof REPORT_FILTER_KEYS)[number]

export type ReportFilters = Partial<Record<ReportFilterKey, string>>

export interface ReportColumn {
  key: string
  label: string
  /** Tipo de dato de la columna (p. ej. `string`, `integer`, `decimal`, `date`, `datetime`). */
  type: string
}

export interface ReportCatalogItem {
  code: string
  name: string
  description: string
  audience: ReportAudience
  /** Filtros aplicables al reporte. */
  filters: string[]
  columns: ReportColumn[]
}

export type ReportRow = Record<string, string | number | boolean | null>

export interface ReportResult {
  code: string
  name: string
  columns: ReportColumn[]
  rows: ReportRow[]
  total: number
  page: number
  page_size: number
  summary: Record<string, string | number | null | Record<string, string | number>>
  filters_applied: Record<string, string>
  filters_ignored: string[]
  generated_at: string
}

export interface ReportParams extends PageParams, ReportFilters {}

export interface IndicatorPeriod {
  date_from: string | null
  date_to: string | null
}

export interface Indicator {
  code: string
  name: string
  value: number | null
  unit: string
  formula: string
  numerator: number | null
  denominator: number | null
  sample_size: number | null
  period: IndicatorPeriod
  available: boolean
  basis: string | null
  note: string | null
  /** Solo `incidents_by_period`: conteo por tipo. */
  breakdown?: Record<string, number> | { label?: string; type?: string; count: number }[] | null
}

export interface IndicatorParams {
  date_from?: string
  date_to?: string
  customer_id?: string
}

export interface PortalOverview {
  stock: {
    on_hand: number
    available: number
    reserved: number
    blocked: number
    inspection: number
  }
  open_orders: number
  shipments_in_transit: number
  recent_deliveries: Record<string, string | number | null>[]
  open_incidents: number
  generated_at: string
}

export type PortalDocumentKind =
  "request_attachment" | "receipt_evidence" | "delivery_evidence" | "incident_evidence"

export interface PortalDocument {
  kind: PortalDocumentKind
  id: string
  file_name: string
  content_type: string | null
  size_bytes: number | null
  created_at: string
  /** Referencia de negocio (número de pedido, recepción, etc.), si el backend la informa. */
  reference?: string | null
}

export interface PortalDocumentParams extends PageParams {
  customer_id?: string
  kind?: PortalDocumentKind
}
