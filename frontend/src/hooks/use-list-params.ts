import { useCallback } from "react"
import { useSearchParams } from "react-router"

/** Filtro de estado activo/inactivo de los datos maestros. */
export type ActiveFilter = "all" | "active" | "inactive"

const STATUS_PARAM: Record<Exclude<ActiveFilter, "all">, string> = {
  active: "activos",
  inactive: "inactivos",
}

function parsePage(raw: string | null): number {
  const page = Number(raw)
  return Number.isInteger(page) && page >= 1 ? page : 1
}

function parseStatus(raw: string | null): ActiveFilter {
  if (raw === STATUS_PARAM.active) return "active"
  if (raw === STATUS_PARAM.inactive) return "inactive"
  return "all"
}

export interface ListParamsChange {
  q?: string
  page?: number
  status?: ActiveFilter
  /** Filtros adicionales del listado (`""` quita el filtro). Cambiarlos vuelve a la página 1. */
  filters?: Record<string, string>
}

const NO_FILTERS: readonly string[] = []

/**
 * Estado de búsqueda, filtro y página de un listado, persistido en la URL
 * (`?q=...&estado=activos&pagina=2`) para poder compartir y navegar con atrás/adelante.
 * `filterKeys` declara filtros adicionales (p. ej. `["cliente", "categoria"]`), también en la URL.
 */
export function useListSearchParams<K extends string = never>(
  filterKeys: readonly K[] = NO_FILTERS as readonly K[]
) {
  const [searchParams, setSearchParams] = useSearchParams()

  const q = searchParams.get("q") ?? ""
  const page = parsePage(searchParams.get("pagina"))
  const status = parseStatus(searchParams.get("estado"))

  const update = useCallback(
    (change: ListParamsChange) => {
      setSearchParams(
        (previous) => {
          const next = new URLSearchParams(previous)
          if (change.q !== undefined) {
            if (change.q) next.set("q", change.q)
            else next.delete("q")
          }
          if (change.status !== undefined) {
            if (change.status === "all") next.delete("estado")
            else next.set("estado", STATUS_PARAM[change.status])
          }
          for (const [key, value] of Object.entries(change.filters ?? {})) {
            if (value) next.set(key, value)
            else next.delete(key)
          }
          // Cambiar la búsqueda o un filtro vuelve a la primera página.
          const filtering =
            change.q !== undefined || change.status !== undefined || change.filters !== undefined
          const nextPage = change.page ?? (filtering ? 1 : undefined)
          if (nextPage !== undefined) {
            if (nextPage > 1) next.set("pagina", String(nextPage))
            else next.delete("pagina")
          }
          return next
        },
        { replace: true }
      )
    },
    [setSearchParams]
  )

  const filters = Object.fromEntries(
    filterKeys.map((key) => [key, searchParams.get(key) ?? ""])
  ) as Record<K, string>
  const hasExtraFilters = filterKeys.some((key) => Boolean(searchParams.get(key)))

  return {
    q,
    filters,
    page,
    status,
    /** Valor para el parámetro `is_active` de la API (`undefined` = todos). */
    isActive: status === "all" ? undefined : status === "active",
    hasFilters: q !== "" || status !== "all" || hasExtraFilters,
    update,
    /** Quita la búsqueda, el estado y los filtros adicionales. */
    clearFilters: () =>
      update({
        q: "",
        status: "all",
        filters: Object.fromEntries(filterKeys.map((key) => [key, ""])),
      }),
  }
}
