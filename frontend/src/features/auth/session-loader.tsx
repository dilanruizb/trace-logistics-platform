import { LoaderCircle } from "lucide-react"

import { Brand } from "@/components/brand"

/** Pantalla completa mientras se restaura la sesión al cargar la app. */
export function SessionLoader() {
  return (
    <div
      role="status"
      aria-live="polite"
      aria-label="Restaurando sesión"
      className="flex min-h-svh flex-col items-center justify-center gap-6 bg-muted/40 p-6"
    >
      <Brand />
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <LoaderCircle className="size-4 animate-spin" aria-hidden="true" />
        Verificando tu sesión…
      </div>
    </div>
  )
}
