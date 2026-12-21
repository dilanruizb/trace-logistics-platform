import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query"

import { useAuth } from "@/features/auth/auth-context"
import { saveBlob } from "@/features/receipts/evidence-file"
import {
  downloadPortalDocument,
  exportReport,
  getPortalOverview,
  getReport,
  listIndicators,
  listPortalDocuments,
  listReports,
} from "@/services/reports"
import type {
  ExportFormat,
  IndicatorParams,
  PortalDocument,
  PortalDocumentParams,
  ReportFilters,
  ReportParams,
} from "@/types/reports"

export const reportsKeys = {
  all: ["reports"] as const,
  catalog: ["reports", "catalog"] as const,
  detail: (code: string, params: ReportParams) => ["reports", "detail", code, params] as const,
  indicators: (params: IndicatorParams) => ["reports", "indicators", params] as const,
  overview: (customerId: string) => ["reports", "portal", "overview", customerId] as const,
  documents: (params: PortalDocumentParams) => ["reports", "portal", "documents", params] as const,
}

/** Acceso a reportes del usuario (solo decide qué mostrar; el backend autoriza). */
export function useReportsAccess() {
  const { user, hasPermission } = useAuth()
  return {
    isExternal: user?.user_type === "external",
    canRead: hasPermission("reports.read"),
    canExport: hasPermission("reports.export"),
  }
}

export function useReportCatalog() {
  return useQuery({
    queryKey: reportsKeys.catalog,
    queryFn: ({ signal }) => listReports({ signal }),
    staleTime: 5 * 60_000,
  })
}

export function useReport(code: string, params: ReportParams) {
  return useQuery({
    queryKey: reportsKeys.detail(code, params),
    queryFn: ({ signal }) => getReport(code, params, { signal }),
    placeholderData: keepPreviousData,
    enabled: code !== "",
  })
}

/** Exporta y descarga el archivo (con el token de acceso; no se abre una URL pública). */
export function useExportReport(code: string) {
  return useMutation({
    mutationFn: async ({ format, filters }: { format: ExportFormat; filters: ReportFilters }) => {
      const file = await exportReport(code, format, filters)
      const date = new Date().toISOString().slice(0, 10)
      saveBlob(file.blob, file.fileName ?? `${code}_${date}.${format}`)
    },
  })
}

export function useIndicators(params: IndicatorParams) {
  return useQuery({
    queryKey: reportsKeys.indicators(params),
    queryFn: ({ signal }) => listIndicators(params, { signal }),
    placeholderData: keepPreviousData,
  })
}

export function usePortalOverview(customerId: string, enabled = true) {
  return useQuery({
    queryKey: reportsKeys.overview(customerId),
    queryFn: ({ signal }) => getPortalOverview(customerId || undefined, { signal }),
    enabled,
  })
}

export function usePortalDocuments(params: PortalDocumentParams, enabled = true) {
  return useQuery({
    queryKey: reportsKeys.documents(params),
    queryFn: ({ signal }) => listPortalDocuments(params, { signal }),
    placeholderData: keepPreviousData,
    enabled,
  })
}

export function useDownloadPortalDocument(customerId?: string) {
  return useMutation({
    mutationFn: async (document: PortalDocument) => {
      const file = await downloadPortalDocument(document.kind, document.id, customerId)
      saveBlob(file.blob, file.fileName ?? document.file_name)
    },
  })
}
