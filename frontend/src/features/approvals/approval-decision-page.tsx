import { zodResolver } from "@hookform/resolvers/zod"
import { ArrowLeft, Check, LoaderCircle, ShieldAlert, X } from "lucide-react"
import { useState } from "react"
import { useForm, useWatch, type Control } from "react-hook-form"
import { Link, useNavigate, useParams } from "react-router"

import { QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { FieldMessage, FormErrorAlert, TextareaField } from "@/components/form-fields"
import { PriorityBadge, RequestStatusBadge } from "@/components/order-badges"
import { ReasonDialog, type ReasonRequest } from "@/components/reason-dialog"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Form, FormControl, FormField, FormItem, FormMessage } from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import {
  APPROVAL_CODE_FIELDS,
  APPROVAL_FIELDS,
  approvalDefaults,
  approvalSchema,
  toApproveBody,
  type ApprovalFormInput,
  type ApprovalFormValues,
} from "@/features/approvals/approval-schema"
import { useAuth } from "@/features/auth/auth-context"
import { ApprovalHistory } from "@/features/requests/approval-history"
import { LineAvailability } from "@/features/requests/line-availability"
import { RequestAttachments } from "@/features/requests/request-attachments"
import {
  countingApprovals,
  destinationAddress,
  destinationContact,
} from "@/features/requests/request-format"
import { isOutbound } from "@/features/requests/request-schema"
import { useApproveRequest, useRejectRequest, useRequest } from "@/features/requests/use-requests"
import { formatPlainDate, UNIT_LABELS } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import { REQUEST_TYPE_LABELS } from "@/lib/order-labels"
import { formatQuantity } from "@/lib/quantity"
import type { OperationRequest, RequestLine } from "@/types/requests"

type DecisionControl = Control<ApprovalFormInput, unknown, ApprovalFormValues>

function DecisionRow({
  control,
  index,
  line,
  request,
  showAvailability,
}: {
  control: DecisionControl
  index: number
  line: RequestLine
  request: OperationRequest
  showAvailability: boolean
}) {
  const approved = useWatch({ control, name: `lines.${index}.approved_quantity` })
  return (
    <TableRow>
      <TableCell className="px-4 py-3 align-top">
        <div className="flex min-w-0 flex-col gap-0.5">
          <span className="max-w-72 truncate">{line.product_name}</span>
          <span className="font-mono text-xs text-muted-foreground">
            {line.product_sku}
            {line.lot_code && ` · Lote ${line.lot_code}`}
          </span>
        </div>
      </TableCell>
      <TableCell className="px-4 py-3 text-right align-top font-medium tabular-nums">
        {formatQuantity(line.quantity)}
        <div className="text-xs font-normal text-muted-foreground">
          {UNIT_LABELS[line.unit_of_measure] ?? line.unit_of_measure}
        </div>
      </TableCell>
      {showAvailability && (
        <TableCell className="min-w-56 px-4 py-3 align-top">
          <LineAvailability
            customerId={request.customer_id}
            warehouseId={request.warehouse_id}
            productId={line.product_id}
            lotId={line.lot_id}
            quantity={(approved ?? "").replace(",", ".")}
          />
        </TableCell>
      )}
      <TableCell className="w-40 px-4 py-3 align-top">
        <FormField
          control={control}
          name={`lines.${index}.approved_quantity`}
          render={({ field }) => (
            <FormItem>
              <FormControl>
                <Input
                  {...field}
                  inputMode="decimal"
                  aria-label={`Cantidad aprobada de ${line.product_sku}`}
                  className="text-right tabular-nums"
                />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
      </TableCell>
    </TableRow>
  )
}

function DecisionForm({ request }: { request: OperationRequest }) {
  const navigate = useNavigate()
  const { user, hasPermission } = useAuth()
  const approve = useApproveRequest(request.id)
  const reject = useRejectRequest(request.id)
  const [formError, setFormError] = useState<string | null>(null)
  const [reason, setReason] = useState<ReasonRequest | null>(null)
  const form = useForm<ApprovalFormInput, unknown, ApprovalFormValues>({
    resolver: zodResolver(approvalSchema),
    defaultValues: approvalDefaults(request),
  })

  const isRequester = user?.id === request.requested_by.id
  const selfBlocked = isRequester && !request.self_approval_allowed
  const alreadyDecided = request.approvals.some(
    (approval) =>
      approval.counts &&
      approval.request_version === request.version &&
      approval.approver?.id === user?.id
  )
  const blocked = selfBlocked || alreadyDecided
  const showAvailability = isOutbound(request.request_type) && hasPermission("orders.read")

  const onApprove = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await approve.mutateAsync(toApproveBody(values))
      void navigate(`/solicitudes/${request.id}`)
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: APPROVAL_FIELDS,
          codeFields: APPROVAL_CODE_FIELDS,
        })
      )
    }
  })

  const openReject = () =>
    setReason({
      title: `¿Rechazar la solicitud ${request.number}?`,
      description:
        "La solicitud quedará rechazada (no se puede reabrir). El motivo se informa al solicitante.",
      label: "Motivo del rechazo",
      confirmLabel: "Rechazar",
      destructive: true,
      minLength: 5,
      maxLength: 500,
      fieldName: "rejection_reason",
      onConfirm: async (text) => {
        const notes = form.getValues("notes").trim()
        await reject.mutateAsync({ rejection_reason: text ?? "", notes: notes || null })
        void navigate(`/solicitudes/${request.id}`)
      },
    })

  return (
    <Form {...form}>
      <form
        noValidate
        onSubmit={onApprove}
        className="flex flex-col gap-6"
        aria-label="Decisión de aprobación"
      >
        {selfBlocked && (
          <Alert variant="destructive">
            <ShieldAlert aria-hidden="true" />
            <AlertTitle>No podés aprobar tu propia solicitud</AlertTitle>
            <AlertDescription>
              Sos quien hizo la solicitud y la política de aprobación no permite autoaprobarla: la
              tiene que decidir otra persona.
            </AlertDescription>
          </Alert>
        )}
        {alreadyDecided && (
          <Alert>
            <AlertTitle>Ya registraste tu decisión</AlertTitle>
            <AlertDescription>
              Ya decidiste sobre la versión {request.version} de esta solicitud. Falta la decisión
              de otro aprobador.
            </AlertDescription>
          </Alert>
        )}
        <FormErrorAlert message={formError} title="No se pudo registrar la decisión" />
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Cantidades a aprobar</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-3 px-0">
            <div className="px-4">
              <FieldMessage control={form.control} name="lines" />
            </div>
            <Table aria-label="Líneas a aprobar">
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Producto</TableHead>
                  <TableHead className="px-4 text-right">Pedido</TableHead>
                  {showAvailability && <TableHead className="px-4">Disponibilidad</TableHead>}
                  <TableHead className="px-4">Aprobado</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {request.lines.map((line, index) => (
                  <DecisionRow
                    key={line.id}
                    control={form.control}
                    index={index}
                    line={line}
                    request={request}
                    showAvailability={showAvailability}
                  />
                ))}
              </TableBody>
            </Table>
            <p className="px-4 text-xs text-muted-foreground">
              Podés aprobar menos de lo pedido (hasta 0 en una línea). Si hay varios aprobadores,
              valen las cantidades del último.
            </p>
          </CardContent>
        </Card>
        <TextareaField
          control={form.control}
          name="notes"
          label="Notas de la decisión"
          rows={2}
          disabled={blocked}
        />
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button
            type="button"
            variant="outline"
            onClick={openReject}
            disabled={alreadyDecided || approve.isPending}
          >
            <X aria-hidden="true" />
            Rechazar
          </Button>
          <Button type="submit" disabled={blocked || approve.isPending}>
            {approve.isPending ? (
              <LoaderCircle className="animate-spin" aria-hidden="true" />
            ) : (
              <Check aria-hidden="true" />
            )}
            Aprobar
          </Button>
        </div>
      </form>
      {/* Fuera del <form>: los eventos de un portal burbujean por el árbol de React. */}
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
    </Form>
  )
}

/** Revisión de una solicitud pendiente y registro de la decisión. */
export function ApprovalDecisionPage() {
  const { requestId = "" } = useParams()
  const { data: request, error, isPending, isError, isFetching, refetch } = useRequest(requestId)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/aprobaciones">
        <ArrowLeft aria-hidden="true" />
        Aprobaciones pendientes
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

  const approvedCount = countingApprovals(request).length

  return (
    <div className="flex flex-col gap-6">
      {back}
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

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Solicitud</CardTitle>
        </CardHeader>
        <CardContent>
          <DetailList
            items={[
              { label: "Solicitada por", value: request.requested_by.full_name },
              { label: "Fecha requerida", value: formatPlainDate(request.required_date) },
              {
                label: "Aprobaciones",
                value: `${approvedCount} de ${request.required_approvals} requeridas${
                  request.self_approval_allowed ? " · admite autoaprobación" : ""
                }`,
              },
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
              { label: "Observaciones", value: request.notes, wide: true },
            ]}
          />
        </CardContent>
      </Card>

      {request.status === "SUBMITTED" ? (
        <DecisionForm request={request} />
      ) : (
        <Alert>
          <AlertTitle>La solicitud no está pendiente de aprobación</AlertTitle>
          <AlertDescription>
            <span>
              Ya fue decidida, retirada o cancelada.{" "}
              <Link to={`/solicitudes/${request.id}`} className="underline">
                Ver la solicitud
              </Link>
            </span>
          </AlertDescription>
        </Alert>
      )}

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
          <RequestAttachments request={request} canUpload={false} />
        </CardContent>
      </Card>
    </div>
  )
}
