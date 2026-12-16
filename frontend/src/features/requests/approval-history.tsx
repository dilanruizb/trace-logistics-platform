import { BadgeCheck } from "lucide-react"

import { EmptyState } from "@/components/data-states"
import { ApprovalDecisionBadge } from "@/components/order-badges"
import { ToneBadge } from "@/components/status-badge"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { formatDateTime } from "@/lib/format"
import type { OperationRequest } from "@/types/requests"

/** Historial de decisiones (todas las versiones; las retiradas quedan marcadas). */
export function ApprovalHistory({ request }: { request: OperationRequest }) {
  const approvals = [...request.approvals].sort((a, b) => b.decided_at.localeCompare(a.decided_at))
  if (approvals.length === 0) {
    return <EmptyState icon={BadgeCheck} title="Todavía no hay decisiones registradas." />
  }
  return (
    <Table aria-label="Historial de aprobaciones">
      <TableHeader className="bg-muted/40">
        <TableRow className="hover:bg-transparent">
          <TableHead className="px-4">Versión</TableHead>
          <TableHead className="px-4">Aprobador</TableHead>
          <TableHead className="px-4">Decisión</TableHead>
          <TableHead className="hidden px-4 md:table-cell">Notas / motivo</TableHead>
          <TableHead className="hidden px-4 sm:table-cell">Fecha</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {approvals.map((approval) => (
          <TableRow key={approval.id} className={approval.counts ? undefined : "opacity-70"}>
            <TableCell className="px-4 py-3 align-top">
              <div className="flex flex-col items-start gap-1">
                <span className="tabular-nums">v{approval.request_version}</span>
                {!approval.counts && <ToneBadge tone="neutral">No vigente</ToneBadge>}
              </div>
            </TableCell>
            <TableCell className="px-4 py-3 align-top">
              {approval.approver?.full_name ?? "Sistema"}
            </TableCell>
            <TableCell className="px-4 py-3 align-top">
              <ApprovalDecisionBadge decision={approval.decision} />
            </TableCell>
            <TableCell className="hidden max-w-96 px-4 py-3 align-top text-sm md:table-cell">
              {approval.rejection_reason && (
                <p>
                  <span className="font-medium">Motivo de rechazo:</span>{" "}
                  {approval.rejection_reason}
                </p>
              )}
              {approval.notes && <p className="text-muted-foreground">{approval.notes}</p>}
              {!approval.rejection_reason && !approval.notes && (
                <span className="text-muted-foreground">—</span>
              )}
            </TableCell>
            <TableCell className="hidden px-4 py-3 align-top text-sm text-muted-foreground sm:table-cell">
              {formatDateTime(approval.decided_at)}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
