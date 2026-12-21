import { keepPreviousData, useQuery } from "@tanstack/react-query"

import { useAuth } from "@/features/auth/auth-context"
import { getTimeline, getTrajectory, searchTraceability } from "@/services/traceability"
import type { TimelineKind, TrajectoryParams, TrajectorySubject } from "@/types/audit"

export const traceabilityKeys = {
  all: ["traceability"] as const,
  timeline: (kind: TimelineKind, id: string) => ["traceability", "timeline", kind, id] as const,
  trajectory: (subject: TrajectorySubject, id: string, params: TrajectoryParams) =>
    ["traceability", "trajectory", subject, id, params] as const,
  search: (q: string) => ["traceability", "search", q] as const,
}

export const MIN_SEARCH_LENGTH = 2

export function useTraceabilityAccess() {
  const { hasPermission } = useAuth()
  return { canRead: hasPermission("traceability.read") }
}

export function useTimeline(kind: TimelineKind | undefined, id: string | undefined) {
  return useQuery({
    queryKey: traceabilityKeys.timeline(kind ?? "order", id ?? ""),
    queryFn: ({ signal }) => getTimeline(kind as TimelineKind, id ?? "", { signal }),
    enabled: Boolean(kind && id),
  })
}

export function useTrajectory(
  subject: TrajectorySubject,
  id: string | undefined,
  params: TrajectoryParams
) {
  return useQuery({
    queryKey: traceabilityKeys.trajectory(subject, id ?? "", params),
    queryFn: ({ signal }) => getTrajectory(subject, id ?? "", params, { signal }),
    placeholderData: keepPreviousData,
    enabled: Boolean(id),
  })
}

export function useTraceSearch(q: string) {
  const term = q.trim()
  return useQuery({
    queryKey: traceabilityKeys.search(term),
    queryFn: ({ signal }) => searchTraceability(term, { signal }),
    enabled: term.length >= MIN_SEARCH_LENGTH,
  })
}
