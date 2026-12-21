import { ShieldAlert, ShieldCheck } from "lucide-react"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { pluralize } from "@/lib/format"
import type { IntegrityResult } from "@/types/audit"

/** Resultado de la verificación de la cadena de hashes. */
export function IntegrityResultAlert({
  result,
  scope,
}: {
  result: IntegrityResult
  /** Texto del alcance verificado (p. ej. «de esta entidad»). */
  scope: string
}) {
  if (result.ok) {
    return (
      <Alert role="status">
        <ShieldCheck aria-hidden="true" />
        <AlertTitle>Integridad verificada</AlertTitle>
        <AlertDescription>
          Se verificaron {pluralize(result.checked, "registro", "registros")} {scope} y la cadena de
          hashes es consistente: no se detectaron alteraciones.
        </AlertDescription>
      </Alert>
    )
  }
  return (
    <Alert variant="destructive" role="alert">
      <ShieldAlert aria-hidden="true" />
      <AlertTitle>Se detectó una inconsistencia</AlertTitle>
      <AlertDescription>
        <p>
          Se verificaron {pluralize(result.checked, "registro", "registros")} {scope}: la cadena de
          hashes no es consistente.
        </p>
        {result.first_broken && (
          <p>
            Primer registro afectado:{" "}
            <span className="font-mono break-all">{result.first_broken.audit_id}</span>. Motivo:{" "}
            {result.first_broken.reason}
          </p>
        )}
      </AlertDescription>
    </Alert>
  )
}
