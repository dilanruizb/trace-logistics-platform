import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useMemo, useState } from "react"
import { useForm } from "react-hook-form"

import { FormErrorAlert, SelectField, TextField, TextareaField } from "@/components/form-fields"
import { StockStatusBadge } from "@/components/inventory-badges"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Form } from "@/components/ui/form"
import { useCustomerScope } from "@/features/customers/use-customers"
import {
  movableQuantity,
  OPERATION_CODE_FIELDS,
  OPERATION_FIELD_ALIASES,
  OPERATION_FIELDS,
  operationSchema,
  STATUS_TRANSITIONS,
  statusChangeLabel,
  toOperation,
  type OperationFormInput,
  type OperationFormValues,
  type OperationKind,
} from "@/features/inventory/operation-schema"
import { useInventoryOperation } from "@/features/inventory/use-inventory"
import { useLocationOptions } from "@/features/locations/use-locations"
import { applyApiErrors } from "@/lib/form-errors"
import { STOCK_STATUS_LABELS } from "@/lib/inventory-labels"
import { formatQuantity } from "@/lib/quantity"
import type { InventoryBalance } from "@/types/inventory"

const OPERATION_TITLES: Record<OperationKind, string> = {
  relocation: "Cambiar de ubicación",
  status: "Cambiar estado",
  issue: "Registrar egreso",
  adjustment: "Registrar ajuste",
}

const SUBMIT_LABELS: Record<OperationKind, string> = {
  relocation: "Mover",
  status: "Cambiar estado",
  issue: "Registrar egreso",
  adjustment: "Registrar ajuste",
}

function OperationForm({
  kind,
  balance,
  onDone,
}: {
  kind: OperationKind
  balance: InventoryBalance
  onDone: () => void
}) {
  const scope = useCustomerScope()
  const [formError, setFormError] = useState<string | null>(null)
  const schema = useMemo(() => operationSchema(kind, balance), [kind, balance])
  const transitions = STATUS_TRANSITIONS[balance.stock_status]
  const form = useForm<OperationFormInput, unknown, OperationFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      quantity: balance.serial_id && kind !== "adjustment" ? "1" : "",
      to_location_id: "",
      to_status: transitions.length === 1 ? transitions[0] : "",
      reason: "",
    },
  })
  const locations = useLocationOptions({
    warehouseId: balance.warehouse_id,
    storableOnly: true,
    onlyOperable: true,
    enabled: kind === "relocation",
  })
  const operation = useInventoryOperation()

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await operation.mutateAsync(toOperation(kind, balance, values, !scope.isExternal))
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: OPERATION_FIELDS,
          codeFields: OPERATION_CODE_FIELDS,
          fieldAliases: OPERATION_FIELD_ALIASES,
        })
      )
    }
  })

  const unit = balance.unit_of_measure
  return (
    <Form {...form}>
      <form
        noValidate
        onSubmit={onSubmit}
        className="flex flex-col gap-4"
        aria-label={OPERATION_TITLES[kind]}
      >
        <FormErrorAlert message={formError} title="No se pudo registrar la operación" />
        <dl className="grid gap-2 rounded-md border bg-muted/30 p-3 text-sm sm:grid-cols-2">
          <div className="sm:col-span-2">
            <dt className="text-xs text-muted-foreground">Producto</dt>
            <dd>
              <span className="font-mono">{balance.product_sku}</span> · {balance.product_name}
              {balance.lot_code && ` · Lote ${balance.lot_code}`}
              {balance.serial_number && ` · Serie ${balance.serial_number}`}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Ubicación</dt>
            <dd className="font-mono">{balance.location_code}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Estado</dt>
            <dd>
              <StockStatusBadge status={balance.stock_status} />
            </dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Cantidad</dt>
            <dd className="tabular-nums">{formatQuantity(balance.quantity)}</dd>
          </div>
          {balance.stock_status === "AVAILABLE" && (
            <div>
              <dt className="text-xs text-muted-foreground">Disponible (sin reservas)</dt>
              <dd className="tabular-nums">{formatQuantity(balance.available_quantity)}</dd>
            </div>
          )}
        </dl>

        {kind === "relocation" && (
          <SelectField
            control={form.control}
            name="to_location_id"
            label="Ubicación destino"
            required
            placeholder={locations.isLoading ? "Cargando ubicaciones…" : "Elegí la ubicación"}
            options={locations.options.filter((option) => option.value !== balance.location_id)}
            description="Del mismo depósito. Entre depósitos se usa una transferencia."
          />
        )}
        {kind === "status" && (
          <SelectField
            control={form.control}
            name="to_status"
            label="Estado destino"
            required
            placeholder={transitions.length > 1 ? "Elegí el estado" : undefined}
            options={transitions.map((status) => ({
              value: status,
              label: `${STOCK_STATUS_LABELS[status]} (${statusChangeLabel(balance.stock_status, status)})`,
            }))}
          />
        )}
        <TextField
          control={form.control}
          name="quantity"
          label={kind === "adjustment" ? "Diferencia (con signo)" : "Cantidad"}
          required
          inputMode="decimal"
          readOnly={Boolean(balance.serial_id) && kind !== "adjustment"}
          description={
            kind === "adjustment"
              ? `Positiva para sumar, negativa para descontar (p. ej. -2). Unidad: ${unit}.`
              : `Hasta ${formatQuantity(movableQuantity(balance))} ${unit}.`
          }
        />
        <TextareaField
          control={form.control}
          name="reason"
          label="Motivo"
          required={kind !== "relocation"}
          placeholder={kind === "adjustment" ? "Entre 5 y 500 caracteres." : undefined}
        />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={operation.isPending}>
            Cancelar
          </Button>
          <Button
            type="submit"
            variant={kind === "issue" ? "destructive" : "default"}
            disabled={operation.isPending}
          >
            {operation.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {SUBMIT_LABELS[kind]}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

export interface BalanceOperationRequest {
  kind: OperationKind
  balance: InventoryBalance
}

/** Operación sobre un saldo (cambio de ubicación, de estado, egreso o ajuste). */
export function BalanceOperationDialog({
  request,
  onClose,
}: {
  request: BalanceOperationRequest | null
  onClose: () => void
}) {
  return (
    <Dialog open={request !== null} onOpenChange={(open) => !open && onClose()}>
      {request && (
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{OPERATION_TITLES[request.kind]}</DialogTitle>
            <DialogDescription>
              El movimiento queda registrado y no se puede modificar: las correcciones se hacen con
              una reversión o un ajuste.
            </DialogDescription>
          </DialogHeader>
          <OperationForm
            key={`${request.kind}-${request.balance.id}`}
            kind={request.kind}
            balance={request.balance}
            onDone={onClose}
          />
        </DialogContent>
      )}
    </Dialog>
  )
}
