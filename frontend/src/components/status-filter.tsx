import { Button } from "@/components/ui/button"
import type { ActiveFilter } from "@/hooks/use-list-params"
import { cn } from "@/lib/utils"

const OPTIONS: { value: ActiveFilter; label: string }[] = [
  { value: "all", label: "Todos" },
  { value: "active", label: "Activos" },
  { value: "inactive", label: "Inactivos" },
]

interface StatusFilterProps {
  value: ActiveFilter
  onChange: (value: ActiveFilter) => void
  label?: string
}

/** Selector segmentado de estado activo/inactivo. */
export function StatusFilter({ value, onChange, label = "Filtrar por estado" }: StatusFilterProps) {
  return (
    <div
      role="group"
      aria-label={label}
      className="inline-flex w-fit items-center rounded-md border bg-muted/40 p-0.5"
    >
      {OPTIONS.map((option) => {
        const selected = option.value === value
        return (
          <Button
            key={option.value}
            type="button"
            variant="ghost"
            size="sm"
            aria-pressed={selected}
            onClick={() => onChange(option.value)}
            className={cn(
              "h-7 px-3 text-xs font-medium text-muted-foreground",
              selected && "bg-background text-foreground shadow-xs hover:bg-background"
            )}
          >
            {option.label}
          </Button>
        )
      })}
    </div>
  )
}
