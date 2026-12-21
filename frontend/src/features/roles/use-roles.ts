import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { createRole, listPermissions, listRoles, setRolePermissions } from "@/services/roles"
import type { RoleCreate } from "@/types/roles"

export const rolesKeys = {
  all: ["roles"] as const,
  list: ["roles", "list"] as const,
  permissions: ["roles", "permissions"] as const,
}

export function useRoles() {
  return useQuery({
    queryKey: rolesKeys.list,
    queryFn: ({ signal }) => listRoles({ signal }),
  })
}

export function usePermissionCatalog() {
  return useQuery({
    queryKey: rolesKeys.permissions,
    queryFn: ({ signal }) => listPermissions({ signal }),
    staleTime: 5 * 60_000,
  })
}

export function useCreateRole() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: RoleCreate) => createRole(body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: rolesKeys.list }),
  })
}

export function useSetRolePermissions() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (input: { id: number; codes: string[] }) =>
      setRolePermissions(input.id, input.codes),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: rolesKeys.list }),
  })
}
