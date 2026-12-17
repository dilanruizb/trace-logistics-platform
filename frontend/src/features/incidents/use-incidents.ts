import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { useAuth } from "@/features/auth/auth-context"
import { useCustomerScope } from "@/features/customers/use-customers"
import {
  addIncidentComment,
  assignIncident,
  changeIncidentPriority,
  closeIncident,
  createIncident,
  createIncidentType,
  getIncident,
  getIncidentSummary,
  getIncidentTimeline,
  listIncidentAssignees,
  listIncidentComments,
  listIncidentTypes,
  listIncidents,
  reopenIncident,
  resolveIncident,
  setIncidentTypeActive,
  transitionIncident,
  updateIncidentType,
  uploadIncidentEvidence,
  voidIncidentEvidence,
} from "@/services/incidents"
import type {
  AssignBody,
  CommentBody,
  EvidenceUpload,
  IncidentCreate,
  IncidentListParams,
  IncidentTypeCreate,
  IncidentTypeListParams,
  IncidentTypeUpdate,
  PriorityBody,
  ResolveBody,
  TransitionBody,
} from "@/types/incidents"

export const incidentsKeys = {
  all: ["incidents"] as const,
  list: (params: IncidentListParams) => ["incidents", "list", params] as const,
  summary: () => ["incidents", "summary"] as const,
  detail: (id: string) => ["incidents", "detail", id] as const,
  timeline: (id: string) => ["incidents", "detail", id, "timeline"] as const,
  comments: (id: string) => ["incidents", "detail", id, "comments"] as const,
  types: (params: IncidentTypeListParams) => ["incident-types", params] as const,
  typesAll: ["incident-types"] as const,
}

/** Acceso a incidencias del usuario autenticado (solo decide qué mostrar). */
export function useIncidentAccess() {
  const { user, hasPermission } = useAuth()
  const scope = useCustomerScope()
  const internal = user?.user_type !== "external"
  return {
    isExternal: scope.isExternal,
    canRead: hasPermission("incidents.read"),
    canCreate: hasPermission("incidents.create"),
    canManage: internal && hasPermission("incidents.manage"),
    canApproveClosure: internal && hasPermission("incidents.approve_closure"),
    canReopen: internal && hasPermission("incidents.reopen"),
    canConfigure: internal && hasPermission("incidents.configure"),
  }
}

export function useIncidents(params: IncidentListParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: incidentsKeys.list(params),
    queryFn: ({ signal }) => listIncidents(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

export function useIncidentSummary() {
  return useQuery({
    queryKey: incidentsKeys.summary(),
    queryFn: ({ signal }) => getIncidentSummary({ signal }),
  })
}

export function useIncident(id: string) {
  return useQuery({
    queryKey: incidentsKeys.detail(id),
    queryFn: ({ signal }) => getIncident(id, { signal }),
  })
}

export function useIncidentTimeline(id: string) {
  return useQuery({
    queryKey: incidentsKeys.timeline(id),
    queryFn: ({ signal }) => getIncidentTimeline(id, { signal }),
  })
}

export function useIncidentComments(id: string) {
  return useQuery({
    queryKey: incidentsKeys.comments(id),
    queryFn: ({ signal }) => listIncidentComments(id, { signal }),
  })
}

export function useIncidentTypes(
  params: IncidentTypeListParams = {},
  options: { enabled?: boolean } = {}
) {
  return useQuery({
    queryKey: incidentsKeys.types(params),
    queryFn: ({ signal }) => listIncidentTypes(params, { signal }),
    enabled: options.enabled ?? true,
  })
}

/** Opciones de tipos para selects y filtros. `onlyActive` para altas nuevas. */
export function useIncidentTypeOptions({ onlyActive = false }: { onlyActive?: boolean } = {}) {
  const query = useIncidentTypes(onlyActive ? { is_active: true } : {})
  const types = query.data ?? []
  return {
    types,
    options: types.map((type) => ({
      value: type.id,
      label: type.is_active ? type.name : `${type.name} (inactivo)`,
    })),
    isLoading: query.isPending,
    isError: query.isError,
  }
}

/**
 * Candidatos a responsable: `GET /incidents/assignees` (usuarios internos activos con
 * `incidents.manage` para el cliente; requiere `incidents.manage`). El backend vuelve a validar al
 * asignar (`assignee_not_eligible`).
 */
export function useAssigneeOptions(customerId: string | null | undefined, enabled = true) {
  const query = useQuery({
    queryKey: [...incidentsKeys.all, "assignees", customerId ?? null] as const,
    queryFn: ({ signal }) => listIncidentAssignees(customerId, { signal }),
    enabled,
  })
  return {
    options: (query.data ?? []).map((a) => ({ value: a.id, label: a.full_name })),
    isLoading: enabled && query.isPending,
    isError: query.isError,
  }
}

/** Una incidencia no toca otros módulos (no modifica operaciones confirmadas). */
function useInvalidateIncidents() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: incidentsKeys.all })
}

export function useCreateIncident() {
  const invalidate = useInvalidateIncidents()
  return useMutation({
    mutationFn: (body: IncidentCreate) => createIncident(body),
    onSuccess: () => invalidate(),
  })
}

export function useUploadIncidentEvidence(incidentId: string) {
  const invalidate = useInvalidateIncidents()
  return useMutation({
    mutationFn: (upload: EvidenceUpload) => uploadIncidentEvidence(incidentId, upload),
    onSuccess: () => invalidate(),
  })
}

export function useVoidIncidentEvidence(incidentId: string) {
  const invalidate = useInvalidateIncidents()
  return useMutation({
    mutationFn: ({ evidenceId, reason }: { evidenceId: string; reason: string }) =>
      voidIncidentEvidence(incidentId, evidenceId, reason),
    onSuccess: () => invalidate(),
  })
}

export function useAddIncidentComment(incidentId: string) {
  const invalidate = useInvalidateIncidents()
  return useMutation({
    mutationFn: (body: CommentBody) => addIncidentComment(incidentId, body),
    onSuccess: () => invalidate(),
  })
}

export function useAssignIncident(incidentId: string) {
  const invalidate = useInvalidateIncidents()
  return useMutation({
    mutationFn: (body: AssignBody) => assignIncident(incidentId, body),
    onSuccess: () => invalidate(),
  })
}

export function useTransitionIncident(incidentId: string) {
  const invalidate = useInvalidateIncidents()
  return useMutation({
    mutationFn: (body: TransitionBody) => transitionIncident(incidentId, body),
    onSuccess: () => invalidate(),
  })
}

export function useChangeIncidentPriority(incidentId: string) {
  const invalidate = useInvalidateIncidents()
  return useMutation({
    mutationFn: (body: PriorityBody) => changeIncidentPriority(incidentId, body),
    onSuccess: () => invalidate(),
  })
}

export function useResolveIncident(incidentId: string) {
  const invalidate = useInvalidateIncidents()
  return useMutation({
    mutationFn: (body: ResolveBody) => resolveIncident(incidentId, body),
    onSuccess: () => invalidate(),
  })
}

export function useCloseIncident(incidentId: string) {
  const invalidate = useInvalidateIncidents()
  return useMutation({
    mutationFn: (notes: string | null) => closeIncident(incidentId, notes),
    onSuccess: () => invalidate(),
  })
}

export function useReopenIncident(incidentId: string) {
  const invalidate = useInvalidateIncidents()
  return useMutation({
    mutationFn: (reason: string) => reopenIncident(incidentId, reason),
    onSuccess: () => invalidate(),
  })
}

export function useSaveIncidentType() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id?: string; body: IncidentTypeCreate | IncidentTypeUpdate }) =>
      id
        ? updateIncidentType(id, body as IncidentTypeUpdate)
        : createIncidentType(body as IncidentTypeCreate),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: incidentsKeys.typesAll }),
  })
}

export function useSetIncidentTypeActive() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) =>
      setIncidentTypeActive(id, active),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: incidentsKeys.typesAll }),
  })
}
