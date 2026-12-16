import { History } from "lucide-react"
import { useId } from "react"

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { DetailList } from "@/components/detail-list"
import { formatDateTime } from "@/lib/format"
import type { AuditFields } from "@/types/common"

/** Tarjeta de auditoría: quién y cuándo creó y modificó el registro. */
export function AuditCard({ record }: { record: AuditFields }) {
  const titleId = useId()
  return (
    <Card className="gap-4" role="region" aria-labelledby={titleId}>
      <CardHeader>
        <CardTitle id={titleId} className="flex items-center gap-2 text-base">
          <History className="size-4 text-muted-foreground" aria-hidden="true" />
          Auditoría
        </CardTitle>
      </CardHeader>
      <CardContent>
        <DetailList
          className="sm:grid-cols-1"
          items={[
            { label: "Creado por", value: record.created_by?.full_name ?? "Sistema" },
            { label: "Fecha de alta", value: formatDateTime(record.created_at) },
            { label: "Modificado por", value: record.updated_by?.full_name ?? "Sistema" },
            { label: "Última modificación", value: formatDateTime(record.updated_at) },
          ]}
        />
      </CardContent>
    </Card>
  )
}
