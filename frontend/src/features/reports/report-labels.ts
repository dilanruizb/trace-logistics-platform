import type { PortalDocumentKind, ReportColumn, ReportRow } from "@/types/reports"
import { formatDate, formatDateTime } from "@/lib/format"

export const PORTAL_KIND_LABELS: Record<PortalDocumentKind, string> = {
  request_attachment: "Adjunto de solicitud",
  receipt_evidence: "Evidencia de recepción",
  delivery_evidence: "Evidencia de entrega",
  incident_evidence: "Evidencia de incidencia",
}

export const PORTAL_KINDS = Object.keys(PORTAL_KIND_LABELS) as PortalDocumentKind[]

/** "stock_on_hand" => "Stock on hand" cuando no hay etiqueta propia. */
const SUMMARY_LABELS: Record<string, string> = {
  total_rows: "Total de filas",
  by_status: "Por estado",
  by_result: "Por resultado",
  by_failure_reason: "Por motivo de falla",
}

export function humanizeKey(key: string): string {
  const known = SUMMARY_LABELS[key]
  if (known) return known
  const text = key.replace(/^by_/, "por_").replace(/_/g, " ").trim()
  return text.charAt(0).toUpperCase() + text.slice(1)
}

const NUMERIC_TYPES = new Set(["number", "integer", "int", "decimal", "float", "quantity"])

export function isNumericColumn(column: ReportColumn): boolean {
  return NUMERIC_TYPES.has(column.type)
}

/** Formatea una celda según el tipo de la columna. */
export function formatCell(column: ReportColumn, row: ReportRow): string {
  const value = row[column.key]
  if (value === null || value === undefined || value === "") return "—"
  if (column.type === "date") return formatDate(String(value))
  if (column.type === "datetime") return formatDateTime(String(value))
  if (typeof value === "number") return value.toLocaleString("es-AR", { maximumFractionDigits: 3 })
  if (typeof value === "boolean") return value ? "Sí" : "No"
  return String(value)
}

export function formatNumber(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined) return "—"
  return value.toLocaleString("es-AR", { maximumFractionDigits: digits })
}
