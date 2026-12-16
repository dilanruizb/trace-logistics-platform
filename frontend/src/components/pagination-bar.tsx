import { ChevronLeft, ChevronRight } from "lucide-react"

import { Button } from "@/components/ui/button"

interface PaginationBarProps {
  page: number
  pages: number
  pageSize: number
  total: number
  onPageChange: (page: number) => void
  disabled?: boolean
}

/** Pie de tabla con el rango visible y navegación anterior/siguiente. */
export function PaginationBar({
  page,
  pages,
  pageSize,
  total,
  onPageChange,
  disabled = false,
}: PaginationBarProps) {
  const from = total === 0 ? 0 : (page - 1) * pageSize + 1
  const to = Math.min(page * pageSize, total)
  const lastPage = Math.max(pages, 1)

  return (
    <nav
      aria-label="Paginación"
      className="flex flex-col items-center justify-between gap-3 text-sm text-muted-foreground sm:flex-row"
    >
      <p aria-live="polite">
        Mostrando{" "}
        <span className="font-medium text-foreground">{from.toLocaleString("es-AR")}</span>–
        <span className="font-medium text-foreground">{to.toLocaleString("es-AR")}</span> de{" "}
        <span className="font-medium text-foreground">{total.toLocaleString("es-AR")}</span>
      </p>
      <div className="flex items-center gap-2">
        <span>
          Página {Math.min(page, lastPage)} de {lastPage}
        </span>
        <Button
          variant="outline"
          size="icon-sm"
          onClick={() => onPageChange(page - 1)}
          disabled={disabled || page <= 1}
          aria-label="Página anterior"
        >
          <ChevronLeft aria-hidden="true" />
        </Button>
        <Button
          variant="outline"
          size="icon-sm"
          onClick={() => onPageChange(page + 1)}
          disabled={disabled || page >= lastPage}
          aria-label="Página siguiente"
        >
          <ChevronRight aria-hidden="true" />
        </Button>
      </div>
    </nav>
  )
}
