import { ShieldX } from "lucide-react"
import { Link } from "react-router"

import { Button } from "@/components/ui/button"

export function ForbiddenPage() {
  return (
    <div className="flex flex-col items-center justify-center gap-4 py-20 text-center">
      <div className="flex size-12 items-center justify-center rounded-full bg-destructive/10 text-destructive">
        <ShieldX className="size-6" aria-hidden="true" />
      </div>
      <div className="flex flex-col gap-1">
        <p className="text-sm font-medium text-muted-foreground">Error 403</p>
        <h1 className="text-2xl font-semibold tracking-tight">Sin permisos</h1>
        <p className="max-w-md text-sm text-muted-foreground">
          Tu usuario no tiene permisos para acceder a esta sección. Si creés que deberías tener
          acceso, contactá al administrador de tu organización.
        </p>
      </div>
      <Button asChild>
        <Link to="/">Volver al panel</Link>
      </Button>
    </div>
  )
}
