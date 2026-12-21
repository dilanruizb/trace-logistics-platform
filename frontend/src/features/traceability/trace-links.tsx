import { Route, Waypoints } from "lucide-react"
import { Link } from "react-router"

import { Button } from "@/components/ui/button"
import { Can } from "@/features/auth/can"
import { timelinePath, trajectoryPath } from "@/lib/audit-labels"
import type { TimelineKind, TrajectorySubject } from "@/types/audit"

/** «Línea de tiempo» desde el detalle de un pedido, recepción o envío. Requiere `traceability.read`. */
export function TimelineButton({ kind, id }: { kind: TimelineKind; id: string }) {
  return (
    <Can permission="traceability.read">
      <Button variant="outline" asChild>
        <Link to={timelinePath(kind, id)}>
          <Route aria-hidden="true" />
          Línea de tiempo
        </Link>
      </Button>
    </Can>
  )
}

/** «Trayectoria» desde un producto. Requiere `traceability.read`. */
export function TrajectoryButton({ subject, id }: { subject: TrajectorySubject; id: string }) {
  return (
    <Can permission="traceability.read">
      <Button variant="outline" asChild>
        <Link to={trajectoryPath(subject, id)}>
          <Waypoints aria-hidden="true" />
          Trayectoria
        </Link>
      </Button>
    </Can>
  )
}

/** Acceso compacto a la trayectoria para filas de tablas (lotes, series). */
export function TrajectoryIconLink({
  subject,
  id,
  name,
}: {
  subject: TrajectorySubject
  id: string
  name: string
}) {
  return (
    <Can permission="traceability.read">
      <Button variant="ghost" size="icon-sm" asChild>
        <Link to={trajectoryPath(subject, id)} aria-label={`Trayectoria de ${name}`}>
          <Waypoints aria-hidden="true" />
        </Link>
      </Button>
    </Can>
  )
}
