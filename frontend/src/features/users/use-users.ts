import { keepPreviousData, useQuery } from "@tanstack/react-query"

import { listUsers } from "@/services/users"
import type { UserListParams } from "@/types/users"

export const usersKeys = {
  all: ["users"] as const,
  list: (params: UserListParams) => ["users", "list", params] as const,
}

/** Listado paginado de usuarios (`GET /users`). Mantiene la página anterior al paginar. */
export function useUsers(params: UserListParams) {
  return useQuery({
    queryKey: usersKeys.list(params),
    queryFn: ({ signal }) => listUsers(params, { signal }),
    placeholderData: keepPreviousData,
  })
}
