import { ArrowLeft, Ban, ExternalLink, Gavel, Pencil, Send, Undo2 } from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router"

import { AuditCard } from "@/components/audit-info"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { PriorityBadge, RequestStatusBadge } from "@/components/order-badges"
import { ReasonDialog, type ReasonRequest } from "@/components/reason-dialog"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useAuth } from "@/features/auth/auth-context"
import { useCustomerScope } from "@/features/customers/use-customers"
import { ApprovalHistory } from "@/features/requests/approval-history"
import { RequestAttachments } from "@/features/requests/request-attachments"
import {
  countingApprovals,
  destinationAddress,
  destinationContact,
} from "@/features/requests/request-format"
import { useRequest, useRequestAction } from "@/features/requests/use-requests"
import { formatPlainDate, TRACKING_LABELS } from "@/lib/catalog-labels"
import { formatDateTime } from "@/lib/format"
import { REQUEST_TYPE_LABELS } from "@/lib/order-labels"
import { formatQuantity } from "@/lib/quantity"
import type { OperationRequest } from "@/types/requests"

/** Pedido u orden de recepción generados al aprobarse. */
function GeneratedLink({ request }: { request: OperationRequest }) {
  const { hasPermission } = useAuth()
  if (request.order_id) {
    return hasPermission("orders.read") ? (
      <Link to={`/pedidos/${request.order_id}`} className="font-mono font-medium hover:underline">
        {request.order_number ?? "Ver pedido"}
      </Link>
    ) : (
      <span className="font-mono">{request.order_number}</span>
    )
  }
  if (request.receipt_order_id) {
    return hasPermission("receipts.read") ? (
      <Link
        to={`/ordenes-recepcion/${request.receipt_order_id}`}
        className="font-mono font-medium hover:underline"
      >
        {request.receipt_order_number ?? "Ver orden de recepción"}
      </Link>
    ) : (
      <span className="font-mono">{request.receipt_order_number}</span>
    )
  }
  return null
}

export function RequestDetailPage() {
  const { requestId = "" } = useParams()
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const { data: request, error, isPending, isError, isFetching, refetch } = useRequest(requestId)
  const action = useRequestAction()
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)
  const [reason, setReason] = useState<ReasonRequest | null>(null)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/solicitudes">
        <ArrowLeft aria-hidden="true" />
        Solicitudes
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando solicitud…
        </span>
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-48 w-full" />
      </div>
    )
  }
  if (isError) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <QueryError
          title="No se pudo cargar la solicitud."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  const canManage = hasPermission("orders.create")
  const isDraft = request.status === "DRAFT"
  const isSubmitted = request.status === "SUBMITTED"
  const canDecide = !scope.isExternal && hasPermission("approvals.decide") && isSubmitted
  const approvedCount = countingApprovals(request).length
  const generated = request.order_id !== null || request.receipt_order_id !== null

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-mono text-2xl font-semibold tracking-tight">{request.number}</h1>
            <RequestStatusBadge status={request.status} />
            <PriorityBadge priority={request.priority} />
          </div>
          <p className="text-sm text-muted-foreground">
            {REQUEST_TYPE_LABELS[request.request_type]} · {request.customer_name} · Depósito{" "}
            {request.warehouse_code} · Versión {request.version}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {canDecide && (
            <Button asChild>
              <Link to={`/aprobaciones/${request.id}`}>
                <Gavel aria-hidden="true" />
                Revisar y decidir
              </Link>
            </Button>
          )}
          {canManage && isDraft && (
            <>
              <Button asChild variant="outline">
                <Link to={`/solicitudes/${request.id}/editar`}>
                  <Pencil aria-hidden="true" />
                  Editar
                </Link>
              </Button>
              <Button
                onClick={() =>
                  setConfirm({
                    title: `¿Enviar la solicitud ${request.number}?`,
                    description:
                      "Se validará de nuevo y pasará a aprobación. Si la política del cliente no exige aprobación, se aprobará y convertirá en este momento.",
                    confirmLabel: "Enviar",
                    onConfirm: () => action.mutateAsync({ id: request.id, action: "submit" }),
                  })
                }
              >
                <Send aria-hidden="true" />
                Enviar a aprobación
              </Button>
            </>
          )}
          {canManage && isSubmitted && (
            <Button
              variant="outline"
              onClick={() =>
                setReason({
                  title: `¿Retirar la solicitud ${request.number}?`,
                  description:
                    "Vuelve a borrador para editarla. Las aprobaciones ya registradas de esta versión dejan de contar (quedan en el historial).",
                  confirmLabel: "Retirar",
                  onConfirm: (text) =>
                    action.mutateAsync({ id: request.id, action: "withdraw", reason: text ?? "" }),
                })
              }
            >
              <Undo2 aria-hidden="true" />
              Retirar
            </Button>
          )}
          {canManage && (isDraft || isSubmitted) && (
            <Button
              variant="outline"
              onClick={() =>
                setReason({
                  title: `¿Cancelar la solicitud ${request.number}?`,
                  description: "La solicitud quedará cancelada. Esta acción no se puede deshacer.",
                  confirmLabel: "Cancelar solicitud",
                  destructive: true,
                  onConfirm: (text) =>
                    action.mutateAsync({ id: request.id, action: "cancel", reason: text ?? "" }),
                })
              }
            >
              <Ban aria-hidden="true" />
              Cancelar solicitud
            </Button>
          )}
        </div>
      </div>

      {request.status === "REJECTED" && request.rejection_reason && (
        <Alert variant="destructive">
          <AlertTitle>Solicitud rechazada</AlertTitle>
          <AlertDescription>{request.rejection_reason}</AlertDescription>
        </Alert>
      )}
      {request.status === "CANCELLED" && request.cancelled_reason && (
        <Alert>
          <AlertTitle>Solicitud cancelada</AlertTitle>
          <AlertDescription>{request.cancelled_reason}</AlertDescription>
        </Alert>
      )}
      {generated && (
        <Alert>
          <ExternalLink aria-hidden="true" />
          <AlertTitle>
            {request.order_id ? "Pedido generado" : "Orden de recepción generada"}
          </AlertTitle>
          <AlertDescription>
            <GeneratedLink request={request} />
          </AlertDescription>
        </Alert>
      )}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Datos de la solicitud</CardTitle>
          </CardHeader>
          <CardContent>
            <DetailList
              items={[
                { label: "Cliente", value: request.customer_name },
                { label: "Tipo", value: REQUEST_TYPE_LABELS[request.request_type] },
                { label: "Depósito", value: request.warehouse_code },
                { label: "Fecha requerida", value: formatPlainDate(request.required_date) },
                { label: "Solicitada por", value: request.requested_by.full_name },
                { label: "Enviada", value: formatDateTime(request.submitted_at) },
                ...(request.request_type === "INBOUND"
                  ? [{ label: "Proveedor", value: request.supplier_name }]
                  : [
                      {
                        label: request.request_type === "DISPATCH" ? "Destinatario" : "Retira",
                        value: request.destination?.recipient_name,
                      },
                      { label: "Dirección", value: destinationAddress(request.destination) },
                      { label: "Contacto", value: destinationContact(request.destination) },
                    ]),
                {
                  label: "Aprobaciones",
                  value:
                    request.status === "DRAFT"
                      ? "Se define al enviarla"
                      : `${approvedCount} de ${request.required_approvals} requeridas${
                          request.self_approval_allowed ? " · admite autoaprobación" : ""
                        }`,
                },
                { label: "Generado", value: <GeneratedLink request={request} /> },
                { label: "Observaciones", value: request.notes, wide: true },
              ]}
            />
          </CardContent>
        </Card>
        <AuditCard record={request} />
      </div>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Productos</CardTitle>
        </CardHeader>
        <CardContent className="px-0">
          <Table aria-label="Líneas de la solicitud">
            <TableHeader className="bg-muted/40">
              <TableRow className="hover:bg-transparent">
                <TableHead className="px-4">Producto</TableHead>
                <TableHead className="px-4">Lote</TableHead>
                <TableHead className="px-4 text-right">Cantidad</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {request.lines.map((line) => (
                <TableRow key={line.id}>
                  <TableCell className="px-4 py-3">
                    <div className="flex min-w-0 flex-col gap-0.5">
                      <span className="max-w-72 truncate">{line.product_name}</span>
                      <span className="font-mono text-xs text-muted-foreground">
                        {line.product_sku} · {TRACKING_LABELS[line.tracking_type]}
                      </span>
                      {line.notes && (
                        <span className="text-xs text-muted-foreground">{line.notes}</span>
                      )}
                    </div>
                  </TableCell>
                  <TableCell className="px-4 py-3 font-mono text-sm">
                    {line.lot_code ?? <span className="text-muted-foreground">Cualquiera</span>}
                  </TableCell>
                  <TableCell className="px-4 py-3 text-right font-medium tabular-nums">
                    {formatQuantity(line.quantity)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Historial de aprobaciones</CardTitle>
        </CardHeader>
        <CardContent className="px-0">
          <ApprovalHistory request={request} />
        </CardContent>
      </Card>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Adjuntos</CardTitle>
        </CardHeader>
        <CardContent>
          <RequestAttachments request={request} canUpload={canManage && (isDraft || isSubmitted)} />
        </CardContent>
      </Card>

      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
    </div>
  )
}
