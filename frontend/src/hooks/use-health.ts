import { useQuery } from "@tanstack/react-query"

import { getHealth } from "@/services/health"

export const HEALTH_QUERY_KEY = ["health"] as const
export const HEALTH_REFETCH_INTERVAL_MS = 30_000

export function useHealth() {
  return useQuery({
    queryKey: HEALTH_QUERY_KEY,
    queryFn: ({ signal }) => getHealth({ signal }),
    refetchInterval: HEALTH_REFETCH_INTERVAL_MS,
  })
}
