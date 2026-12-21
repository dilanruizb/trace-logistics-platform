import { apiClient, apiDownload, toQueryString, type DownloadedFile } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  ExportFormat,
  Indicator,
  IndicatorParams,
  PortalDocument,
  PortalDocumentKind,
  PortalDocumentParams,
  PortalOverview,
  ReportCatalogItem,
  ReportFilters,
  ReportParams,
  ReportResult,
} from "@/types/reports"

interface ReadOptions {
  signal?: AbortSignal
}

function unwrap<T>(value: T[] | { items: T[] }): T[] {
  return Array.isArray(value) ? value : (value?.items ?? [])
}

function filterQuery(filters: ReportFilters) {
  return {
    date_from: filters.date_from,
    date_to: filters.date_to,
    customer_id: filters.customer_id,
    warehouse_id: filters.warehouse_id,
    product_id: filters.product_id,
    status: filters.status?.trim(),
    carrier_id: filters.carrier_id,
    operation_type: filters.operation_type?.trim(),
  }
}

/** `GET /reports` [reports.read]: catálogo filtrado por audiencia. */
export async function listReports(options: ReadOptions = {}): Promise<ReportCatalogItem[]> {
  const result = await apiClient.get<ReportCatalogItem[] | { items: ReportCatalogItem[] }>(
    "/reports",
    { signal: options.signal }
  )
  return unwrap(result)
}

/** `GET /reports/{code}` [reports.read]. */
export function getReport(
  code: string,
  params: ReportParams = {},
  options: ReadOptions = {}
): Promise<ReportResult> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    ...filterQuery(params),
  })
  return apiClient.get<ReportResult>(`/reports/${encodeURIComponent(code)}${query}`, {
    signal: options.signal,
  })
}

/** `GET /reports/{code}/export` [reports.export]: descarga autenticada (blob). */
export function exportReport(
  code: string,
  format: ExportFormat,
  filters: ReportFilters = {}
): Promise<DownloadedFile> {
  const query = toQueryString({ format, ...filterQuery(filters) })
  return apiDownload(`/reports/${encodeURIComponent(code)}/export${query}`)
}

/** `GET /indicators` [reports.read]. */
export async function listIndicators(
  params: IndicatorParams = {},
  options: ReadOptions = {}
): Promise<Indicator[]> {
  const query = toQueryString({
    date_from: params.date_from,
    date_to: params.date_to,
    customer_id: params.customer_id,
  })
  const result = await apiClient.get<Indicator[] | { items: Indicator[] }>(`/indicators${query}`, {
    signal: options.signal,
  })
  return unwrap(result)
}

/** `GET /portal/overview` [reports.read]; los internos indican `customer_id`. */
export function getPortalOverview(
  customerId?: string,
  options: ReadOptions = {}
): Promise<PortalOverview> {
  const query = toQueryString({ customer_id: customerId })
  return apiClient.get<PortalOverview>(`/portal/overview${query}`, { signal: options.signal })
}

/** `GET /portal/documents` [reports.read]. */
export function listPortalDocuments(
  params: PortalDocumentParams = {},
  options: ReadOptions = {}
): Promise<Page<PortalDocument>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    customer_id: params.customer_id,
    kind: params.kind,
  })
  return apiClient.get<Page<PortalDocument>>(`/portal/documents${query}`, {
    signal: options.signal,
  })
}

/** `GET /portal/documents/{kind}/{id}/download` [reports.read]. */
export function downloadPortalDocument(
  kind: PortalDocumentKind,
  id: string,
  customerId?: string
): Promise<DownloadedFile> {
  const query = toQueryString({ customer_id: customerId })
  return apiDownload(
    `/portal/documents/${encodeURIComponent(kind)}/${encodeURIComponent(id)}/download${query}`
  )
}
