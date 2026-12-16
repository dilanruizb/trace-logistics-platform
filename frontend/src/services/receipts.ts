import { apiClient, apiDownload, toQueryString, type DownloadedFile } from "@/services/api-client"
import type { Page } from "@/types/api"
import type { Evidence, Receipt, ReceiptListParams } from "@/types/receipts"

interface ReadOptions {
  signal?: AbortSignal
}

const base = (id: string) => `/receipts/${encodeURIComponent(id)}`

/** `GET /receipts` [receipts.read]. */
export function listReceipts(
  params: ReceiptListParams = {},
  options: ReadOptions = {}
): Promise<Page<Receipt>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    receipt_order_id: params.receipt_order_id,
  })
  return apiClient.get<Page<Receipt>>(`/receipts${query}`, { signal: options.signal })
}

/** `GET /receipts/{id}` [receipts.read]. */
export function getReceipt(id: string, options: ReadOptions = {}): Promise<Receipt> {
  return apiClient.get<Receipt>(base(id), { signal: options.signal })
}

/** `POST /receipts/{id}/evidences` (multipart: `file` y `description`) [receipts.create]. */
export function uploadEvidence(
  receiptId: string,
  file: File,
  description?: string | null
): Promise<Evidence> {
  const form = new FormData()
  form.append("file", file, file.name)
  if (description) form.append("description", description)
  return apiClient.post<Evidence>(`${base(receiptId)}/evidences`, form)
}

/** `GET /receipts/{id}/evidences/{evidence_id}/download`: archivo con el token de la sesión. */
export function downloadEvidence(receiptId: string, evidenceId: string): Promise<DownloadedFile> {
  return apiDownload(`${base(receiptId)}/evidences/${encodeURIComponent(evidenceId)}/download`)
}
