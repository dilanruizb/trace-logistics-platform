import { Route } from "lucide-react"

import { cn } from "@/lib/utils"

export function Brand({
  collapsed = false,
  className,
}: {
  collapsed?: boolean
  className?: string
}) {
  return (
    <div className={cn("flex items-center gap-2.5", className)}>
      <div className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground">
        <Route className="size-4" aria-hidden="true" />
      </div>
      {!collapsed && (
        <div className="flex min-w-0 flex-col leading-tight">
          <span className="text-sm font-semibold tracking-wide">TRACE</span>
          <span className="truncate text-xs text-sidebar-foreground/60">Gestión logística</span>
        </div>
      )}
    </div>
  )
}
