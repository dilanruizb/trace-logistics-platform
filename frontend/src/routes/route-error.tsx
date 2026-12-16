import { TriangleAlert } from "lucide-react"
import { isRouteErrorResponse, useRouteError } from "react-router"

import { Button } from "@/components/ui/button"

/** Pantalla de último recurso cuando una ruta falla al renderizar. */
export function RouteErrorPage() {
  const error = useRouteError()
  const detail = isRouteErrorResponse(error)
    ? `${error.status} ${error.statusText}`
    : error instanceof Error
      ? error.message
      : null

  return (
    <div className="flex min-h-svh flex-col items-center justify-center gap-4 p-6 text-center">
      <div className="flex size-12 items-center justify-center rounded-full bg-destructive/10 text-destructive">
        <TriangleAlert className="size-6" aria-hidden="true" />
      </div>
      <div className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold tracking-tight">Algo salió mal</h1>
        <p className="max-w-md text-sm text-muted-foreground">
          Ocurrió un error inesperado en la aplicación. Recargá la página para intentarlo de nuevo.
        </p>
        {import.meta.env.DEV && detail && (
          <p className="mt-2 font-mono text-xs text-muted-foreground">{detail}</p>
        )}
      </div>
      <Button onClick={() => window.location.assign("/")}>Volver al inicio</Button>
    </div>
  )
}
