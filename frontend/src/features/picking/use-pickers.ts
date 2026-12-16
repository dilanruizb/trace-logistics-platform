import { useQuery } from "@tanstack/react-query"

import { useAuth } from "@/features/auth/auth-context"
import { listAssignableUsers } from "@/services/picking"

/**
 * Candidatos para asignar una preparación (`GET /picking-orders/{id}/assignable-users`, con
 * `picking.manage`): internos activos con `picking.execute` sobre el cliente. El backend vuelve
 * a validar al asignar.
 */
export function useAssignableUsers(pickingId: string) {
  const { hasPermission } = useAuth()
  const enabled = hasPermission("picking.manage")
  const query = useQuery({
    queryKey: ["picking-orders", "detail", pickingId, "assignable-users"] as const,
    queryFn: ({ signal }) => listAssignableUsers(pickingId, { signal }),
    enabled,
  })
  const options = (query.data ?? []).map((user) => ({ value: user.id, label: user.full_name }))
  return {
    options,
    enabled,
    isLoading: enabled && query.isPending,
    isError: query.isError,
  }
}
