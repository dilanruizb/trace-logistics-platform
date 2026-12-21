import { apiClient, toQueryString } from "@/services/api-client"
import type {
  TimelineKind,
  TraceEvent,
  TraceSearchResult,
  Trajectory,
  TrajectoryParams,
  TrajectorySubject,
} from "@/types/audit"

interface ReadOptions {
  signal?: AbortSignal
}

function unwrap<T>(value: T[] | { items: T[] }): T[] {
  return Array.isArray(value) ? value : (value?.items ?? [])
}

const SUBJECT_PATHS: Record<TrajectorySubject, string> = {
  product: "products",
  lot: "lots",
  serial: "serials",
}

/** `GET /traceability/timeline/{kind}/{id}` [traceability.read]: eventos cronológicos. */
export const TIMELINE_PAGE_SIZE = 500
export const TIMELINE_MAX_PAGES = 20

export interface TimelineResult {
  events: TraceEvent[]
  /** Total de eventos según la API (puede superar `events.length` si se alcanzó el tope). */
  total: number
  /** `true` si hay más eventos de los cargados (tope de páginas alcanzado). */
  truncated: boolean
}

interface TimelinePageResponse {
  items: TraceEvent[]
  total?: number
  pages?: number
}

/**
 * `GET /traceability/timeline/{kind}/{id}` [traceability.read]: eventos cronológicos.
 * Pide páginas de 500 y sigue `pages` hasta `TIMELINE_MAX_PAGES`.
 */
export async function getTimeline(
  kind: TimelineKind,
  id: string,
  options: ReadOptions = {}
): Promise<TimelineResult> {
  const basePath = `/traceability/timeline/${kind}/${encodeURIComponent(id)}`
  const events: TraceEvent[] = []
  const seen = new Set<string>()
  let total = 0
  let pages = 1
  for (let page = 1; page <= Math.min(pages, TIMELINE_MAX_PAGES); page += 1) {
    const result = await apiClient.get<TraceEvent[] | TimelinePageResponse>(
      `${basePath}${toQueryString({ page, page_size: TIMELINE_PAGE_SIZE })}`,
      { signal: options.signal }
    )
    for (const event of unwrap(result)) {
      if (!seen.has(event.id)) {
        seen.add(event.id)
        events.push(event)
      }
    }
    if (Array.isArray(result)) break
    pages = result.pages ?? 1
    total = result.total ?? events.length
  }
  total = Math.max(total, events.length)
  return { events, total, truncated: total > events.length && pages > TIMELINE_MAX_PAGES }
}

/** `GET /traceability/products|lots|series/{id}` [traceability.read]. */
export function getTrajectory(
  subject: TrajectorySubject,
  id: string,
  params: TrajectoryParams = {},
  options: ReadOptions = {}
): Promise<Trajectory> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    kind: params.kind,
    date_from: params.date_from,
    date_to: params.date_to,
    lot_id: params.lot_id,
    serial_id: params.serial_id,
  })
  return apiClient.get<Trajectory>(
    `/traceability/${SUBJECT_PATHS[subject]}/${encodeURIComponent(id)}${query}`,
    { signal: options.signal }
  )
}

/** `GET /traceability/search?q` [traceability.read]. */
export async function searchTraceability(
  q: string,
  options: ReadOptions = {}
): Promise<TraceSearchResult[]> {
  const result = await apiClient.get<TraceSearchResult[] | { items: TraceSearchResult[] }>(
    `/traceability/search${toQueryString({ q: q.trim() })}`,
    { signal: options.signal }
  )
  return unwrap(result)
}
