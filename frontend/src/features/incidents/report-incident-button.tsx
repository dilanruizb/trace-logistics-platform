import { TriangleAlert } from "lucide-react"
import { Link } from "react-router"

import { Button } from "@/components/ui/button"
import { useIncidentAccess } from "@/features/incidents/use-incidents"
import { reportIncidentUrl } from "@/lib/incident-labels"
import type { IncidentRelatedType } from "@/types/incidents"

/** «Reportar incidencia» desde el detalle de una operación. Solo con `incidents.create`. */
export function ReportIncidentButton(props: {
  type: IncidentRelatedType
  id: string
  number?: string | null
  customerId?: string | null
}) {
  const access = useIncidentAccess()
  if (!access.canCreate) return null
  return (
    <Button variant="outline" asChild>
      <Link
        to={reportIncidentUrl({
          type: props.type,
          id: props.id,
          number: props.number,
          customerId: props.customerId,
        })}
      >
        <TriangleAlert aria-hidden="true" />
        Reportar incidencia
      </Link>
    </Button>
  )
}
