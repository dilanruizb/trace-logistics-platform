import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query"

import { useAuth } from "@/features/auth/auth-context"
import {
  getAuditEvent,
  listAuditEntityTypes,
  listAuditEvents,
  verifyAuditIntegrity,
} from "@/services/audit"
import type { AuditListParams, IntegrityParams } from "@/types/audit"

export const auditKeys = {
  all: ["audit"] as const,
  list: (params: AuditListParams) => ["audit", "list", params] as const,
  detail: (id: string) => ["audit", "detail", id] as const,
  entityTypes: ["audit", "entity-types"] as const,
}

/** Acceso a la auditoría del usuario autenticado (solo decide qué mostrar). */
export function useAuditAccess() {
  const { user, hasPermission } = useAuth()
  const internal = user?.user_type !== "external"
  return {
    canRead: internal && hasPermission("audit.read"),
    canVerify: internal && hasPermission("audit.verify"),
  }
}

export function useAuditEvents(params: AuditListParams) {
  return useQuery({
    queryKey: auditKeys.list(params),
    queryFn: ({ signal }) => listAuditEvents(params, { signal }),
    placeholderData: keepPreviousData,
  })
}

export function useAuditEvent(auditId: string | undefined) {
  return useQuery({
    queryKey: auditKeys.detail(auditId ?? ""),
    queryFn: ({ signal }) => getAuditEvent(auditId ?? "", { signal }),
    enabled: Boolean(auditId),
  })
}

/** Tipos de entidad auditados (catálogo con etiqueta en español). */
export function useAuditEntityTypes() {
  const query = useQuery({
    queryKey: auditKeys.entityTypes,
    queryFn: ({ signal }) => listAuditEntityTypes({ signal }),
    staleTime: 5 * 60_000,
  })
  const options = (query.data ?? []).map((type) => ({
    value: type.entity_type,
    label: type.label,
  }))
  const labelOf = (entityType: string) =>
    query.data?.find((type) => type.entity_type === entityType)?.label ?? entityType
  return { options, labelOf }
}

/** Verificación de integridad bajo demanda (no se cachea: cada clic recalcula). */
export function useVerifyIntegrity() {
  return useMutation({ mutationFn: (params: IntegrityParams) => verifyAuditIntegrity(params) })
}
