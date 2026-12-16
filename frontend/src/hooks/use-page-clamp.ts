import { useEffect } from "react"

import type { Page } from "@/types/api"

/**
 * Si la página pedida quedó fuera de rango (p. ej. URL vieja o tras desactivar el último registro
 * de la página), vuelve a la última disponible.
 */
export function usePageClamp(
  data: Pick<Page<unknown>, "pages"> | undefined,
  isPlaceholderData: boolean,
  page: number,
  setPage: (page: number) => void
) {
  useEffect(() => {
    if (data && !isPlaceholderData && data.pages > 0 && page > data.pages) {
      setPage(data.pages)
    }
  }, [data, isPlaceholderData, page, setPage])
}
