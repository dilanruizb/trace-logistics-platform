import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  Receipt,
  ReceiptCreate,
  ReceiptOrder,
  ReceiptOrderClose,
  ReceiptOrderCreate,
  ReceiptOrderListParams,
  ReceiptOrderUpdate,
} from "@/types/receipts"

interface ReadOptions {
  signal?: AbortSignal
}

const base = (id: string) => `/receipt-orders/${encodeURIComponent(id)}`

/** `GET /receipt-orders` [receipts.read]. */
export function listReceiptOrders(
  params: ReceiptOrderListParams = {},
  options: ReadOptions = {}
): Promise<Page<ReceiptOrder>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    status: params.status,
  })
  return apiClient.get<Page<ReceiptOrder>>(`/receipt-orders${query}`, { signal: options.signal })
}

/** `GET /receipt-orders/{id}` [receipts.read]. */
export function getReceiptOrder(id: string, options: ReadOptions = {}): Promise<ReceiptOrder> {
  return apiClient.get<ReceiptOrder>(base(id), { signal: options.signal })
}

/** `POST /receipt-orders` [receipts.create]. */
export function createReceiptOrder(body: ReceiptOrderCreate): Promise<ReceiptOrder> {
  return apiClient.post<ReceiptOrder>("/receipt-orders", body)
}

/** `PATCH /receipt-orders/{id}` [receipts.create] (solo `OPEN` sin recepciones). */
export function updateReceiptOrder(id: string, body: ReceiptOrderUpdate): Promise<ReceiptOrder> {
  return apiClient.patch<ReceiptOrder>(base(id), body)
}

/** `POST /receipt-orders/{id}/cancel` [receipts.create] (sin recepciones). */
export function cancelReceiptOrder(id: string): Promise<ReceiptOrder> {
  return apiClient.post<ReceiptOrder>(`${base(id)}/cancel`)
}

/** `POST /receipt-orders/{id}/close` [receipts.create]: registra faltantes y cierra. */
export function closeReceiptOrder(id: string, body: ReceiptOrderClose): Promise<ReceiptOrder> {
  return apiClient.post<ReceiptOrder>(`${base(id)}/close`, body)
}

/**
 * `POST /receipt-orders/{id}/receipts` [receipts.create]: confirma la mercadería recibida.
 * Exige el encabezado `Idempotency-Key` (`^[A-Za-z0-9_-]{8,64}$`): reenviar la misma clave con el
 * mismo cuerpo devuelve la recepción original (200 + `Idempotent-Replayed: true`) sin duplicarla.
 */
export function createReceipt(
  orderId: string,
  body: ReceiptCreate,
  idempotencyKey: string
): Promise<Receipt> {
  return apiClient.post<Receipt>(`${base(orderId)}/receipts`, body, {
    headers: { "Idempotency-Key": idempotencyKey },
  })
}
