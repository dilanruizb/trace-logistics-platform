import type { ReactNode } from "react"

import { cn } from "@/lib/utils"

export interface DetailItem {
  label: string
  value: ReactNode
  /** Ocupa todo el ancho (textos largos). */
  wide?: boolean
}

/** Lista de pares etiqueta/valor para las vistas de detalle. */
export function DetailList({ items, className }: { items: DetailItem[]; className?: string }) {
  return (
    <dl className={cn("grid gap-x-6 gap-y-4 sm:grid-cols-2", className)}>
      {items.map((item) => (
        <div
          key={item.label}
          className={cn("flex min-w-0 flex-col gap-1", item.wide && "sm:col-span-2")}
        >
          <dt className="text-xs font-medium text-muted-foreground">{item.label}</dt>
          <dd className="text-sm break-words">
            {item.value === null || item.value === undefined || item.value === "" ? (
              <span className="text-muted-foreground">—</span>
            ) : (
              item.value
            )}
          </dd>
        </div>
      ))}
    </dl>
  )
}
