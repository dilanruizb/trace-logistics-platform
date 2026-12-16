import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import {
  createAdjustment,
  createIssue,
  createRelocation,
  createStatusChange,
  getMovement,
  listBalances,
  listInventorySummary,
  listMovements,
  reverseMovement,
} from "@/services/inventory"
import type {
  AdjustmentCreate,
  BalanceListParams,
  IssueCreate,
  MovementListParams,
  RelocationCreate,
  StatusChangeCreate,
  SummaryListParams,
} from "@/types/inventory"

export const inventoryKeys = {
  all: ["inventory"] as const,
  balances: (params: BalanceListParams) => ["inventory", "balances", params] as const,
  summary: (params: SummaryListParams) => ["inventory", "summary", params] as const,
  movements: (params: MovementListParams) => ["inventory", "movements", params] as const,
  movement: (id: string) => ["inventory", "movement", id] as const,
}

export function useBalances(params: BalanceListParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: inventoryKeys.balances(params),
    queryFn: ({ signal }) => listBalances(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

export function useInventorySummary(
  params: SummaryListParams,
  options: { enabled?: boolean } = {}
) {
  return useQuery({
    queryKey: inventoryKeys.summary(params),
    queryFn: ({ signal }) => listInventorySummary(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

export function useMovements(params: MovementListParams) {
  return useQuery({
    queryKey: inventoryKeys.movements(params),
    queryFn: ({ signal }) => listMovements(params, { signal }),
    placeholderData: keepPreviousData,
  })
}

export function useMovement(id: string) {
  return useQuery({
    queryKey: inventoryKeys.movement(id),
    queryFn: ({ signal }) => getMovement(id, { signal }),
  })
}

/** Toda operación cambia saldos, movimientos y, eventualmente, reservas y transferencias. */
function useInvalidateInventory() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: inventoryKeys.all }),
      queryClient.invalidateQueries({ queryKey: ["reservations"] }),
      queryClient.invalidateQueries({ queryKey: ["transfers"] }),
    ])
}

export type InventoryOperation =
  | { kind: "relocation"; body: RelocationCreate }
  | { kind: "status"; body: StatusChangeCreate }
  | { kind: "issue"; body: IssueCreate }
  | { kind: "adjustment"; body: AdjustmentCreate }

export function useInventoryOperation() {
  const invalidate = useInvalidateInventory()
  return useMutation({
    mutationFn: (operation: InventoryOperation) => {
      switch (operation.kind) {
        case "relocation":
          return createRelocation(operation.body)
        case "status":
          return createStatusChange(operation.body)
        case "issue":
          return createIssue(operation.body)
        case "adjustment":
          return createAdjustment(operation.body)
      }
    },
    onSuccess: () => invalidate(),
  })
}

export function useReverseMovement() {
  const invalidate = useInvalidateInventory()
  return useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => reverseMovement(id, { reason }),
    onSuccess: () => invalidate(),
  })
}
