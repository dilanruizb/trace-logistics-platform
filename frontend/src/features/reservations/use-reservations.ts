import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import {
  consumeReservation,
  createReservation,
  getReservation,
  listReservations,
  releaseReservation,
} from "@/services/reservations"
import type { ReservationCreate, ReservationListParams } from "@/types/reservations"

export const reservationsKeys = {
  all: ["reservations"] as const,
  list: (params: ReservationListParams) => ["reservations", "list", params] as const,
  detail: (id: string) => ["reservations", "detail", id] as const,
}

export function useReservations(params: ReservationListParams) {
  return useQuery({
    queryKey: reservationsKeys.list(params),
    queryFn: ({ signal }) => listReservations(params, { signal }),
    placeholderData: keepPreviousData,
  })
}

export function useReservation(id: string) {
  return useQuery({
    queryKey: reservationsKeys.detail(id),
    queryFn: ({ signal }) => getReservation(id, { signal }),
  })
}

function useInvalidateReservations() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: reservationsKeys.all }),
      queryClient.invalidateQueries({ queryKey: ["inventory"] }),
    ])
}

export function useCreateReservation() {
  const invalidate = useInvalidateReservations()
  return useMutation({
    mutationFn: (body: ReservationCreate) => createReservation(body),
    onSuccess: () => invalidate(),
  })
}

export function useReservationAction() {
  const invalidate = useInvalidateReservations()
  return useMutation({
    mutationFn: ({
      id,
      action,
      reason,
    }: {
      id: string
      action: "release" | "consume"
      reason: string | null
    }) =>
      action === "release"
        ? releaseReservation(id, { reason })
        : consumeReservation(id, { reason }),
    onSuccess: () => invalidate(),
  })
}
