import { Badge } from "@/components/ui/badge"
import { cn } from "@/lib/utils"

/** Insignia de estado activo/inactivo de un dato maestro. */
export function ActiveBadge({ active }: { active: boolean }) {
  return (
    <Badge
      variant="outline"
      className={cn(
        "gap-1.5",
        active
          ? "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-300"
          : "border-border bg-muted text-muted-foreground"
      )}
    >
      <span
        className={cn(
          "size-1.5 rounded-full",
          active ? "bg-emerald-500" : "bg-muted-foreground/60"
        )}
        aria-hidden="true"
      />
      {active ? "Activo" : "Inactivo"}
    </Badge>
  )
}
