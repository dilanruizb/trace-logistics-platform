import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  AdjustmentCreate,
  BalanceListParams,
  InventoryBalance,
  InventoryMovement,
  InventorySummary,
  IssueCreate,
  MovementListParams,
  MovementReverse,
  RelocationCreate,
  StatusChangeCreate,
  SummaryListParams,
} from "@/types/inventory"

interface ReadOptions {
  signal?: AbortSignal
}

/** `GET /inventory/balances` [inventory.read]. */
export function listBalances(
  params: BalanceListParams = {},
  options: ReadOptions = {}
): Promise<Page<InventoryBalance>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    location_id: params.location_id,
    product_id: params.product_id,
    lot_id: params.lot_id,
    serial_id: params.serial_id,
    stock_status: params.stock_status,
    q: params.q?.trim(),
    include_zero: params.include_zero,
  })
  return apiClient.get<Page<InventoryBalance>>(`/inventory/balances${query}`, {
    signal: options.signal,
  })
}

/** `GET /inventory/summary` [inventory.read]: por cliente + producto + depósito. */
export function listInventorySummary(
  params: SummaryListParams = {},
  options: ReadOptions = {}
): Promise<Page<InventorySummary>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    product_id: params.product_id,
    q: params.q?.trim(),
  })
  return apiClient.get<Page<InventorySummary>>(`/inventory/summary${query}`, {
    signal: options.signal,
  })
}

/** `GET /inventory/movements` [inventory.read] (más nuevos primero). */
export function listMovements(
  params: MovementListParams = {},
  options: ReadOptions = {}
): Promise<Page<InventoryMovement>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    location_id: params.location_id,
    product_id: params.product_id,
    lot_id: params.lot_id,
    serial_id: params.serial_id,
    movement_type: params.movement_type,
    reference_type: params.reference_type?.trim(),
    reference_id: params.reference_id?.trim(),
    date_from: params.date_from,
    date_to: params.date_to,
  })
  return apiClient.get<Page<InventoryMovement>>(`/inventory/movements${query}`, {
    signal: options.signal,
  })
}

/** `GET /inventory/movements/{id}` [inventory.read]. */
export function getMovement(id: string, options: ReadOptions = {}): Promise<InventoryMovement> {
  return apiClient.get<InventoryMovement>(`/inventory/movements/${encodeURIComponent(id)}`, {
    signal: options.signal,
  })
}

/** `POST /inventory/movements/{id}/reverse` [inventory.move]: movimiento compensatorio. */
export function reverseMovement(id: string, body: MovementReverse): Promise<InventoryMovement> {
  return apiClient.post<InventoryMovement>(
    `/inventory/movements/${encodeURIComponent(id)}/reverse`,
    body
  )
}

/** `POST /inventory/relocations` [inventory.move]. */
export function createRelocation(body: RelocationCreate): Promise<InventoryMovement[]> {
  return apiClient.post<InventoryMovement[]>("/inventory/relocations", body)
}

/** `POST /inventory/status-changes` [inventory.move]. */
export function createStatusChange(body: StatusChangeCreate): Promise<InventoryMovement[]> {
  return apiClient.post<InventoryMovement[]>("/inventory/status-changes", body)
}

/** `POST /inventory/issues` [inventory.move]. */
export function createIssue(body: IssueCreate): Promise<InventoryMovement[]> {
  return apiClient.post<InventoryMovement[]>("/inventory/issues", body)
}

/** `POST /inventory/adjustments` [inventory.adjust]. */
export function createAdjustment(body: AdjustmentCreate): Promise<InventoryMovement[]> {
  return apiClient.post<InventoryMovement[]>("/inventory/adjustments", body)
}
