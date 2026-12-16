import { Compass } from "lucide-react"
import { Link } from "react-router"

import { Button } from "@/components/ui/button"

export function NotFoundPage() {
  return (
    <div className="flex flex-col items-center justify-center gap-4 py-20 text-center">
      <div className="flex size-12 items-center justify-center rounded-full bg-muted text-muted-foreground">
        <Compass className="size-6" aria-hidden="true" />
      </div>
      <div className="flex flex-col gap-1">
        <p className="text-sm font-medium text-muted-foreground">Error 404</p>
        <h1 className="text-2xl font-semibold tracking-tight">Página no encontrada</h1>
        <p className="max-w-md text-sm text-muted-foreground">
          La dirección que ingresaste no existe o el módulo todavía no está disponible.
        </p>
      </div>
      <Button asChild>
        <Link to="/">Volver al panel</Link>
      </Button>
    </div>
  )
}
