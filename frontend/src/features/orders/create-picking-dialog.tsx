import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useState } from "react"
import { useForm } from "react-hook-form"
import { useNavigate } from "react-router"
import { z } from "zod"

import { FormErrorAlert, SelectField } from "@/components/form-fields"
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
import { locationLabel, useLocations } from "@/features/locations/use-locations"
import { useCreatePickingOrder } from "@/features/orders/use-orders"
import { applyApiErrors } from "@/lib/form-errors"
import type { Order } from "@/types/orders"

const schema = z.object({
  staging_location_id: z.string().min(1, "Elegí la ubicación de despacho."),
})
type Values = z.infer<typeof schema>

function CreatePickingForm({ order, onDone }: { order: Order; onDone: () => void }) {
  const navigate = useNavigate()
  const create = useCreatePickingOrder(order.id)
  const [formError, setFormError] = useState<string | null>(null)
  const locations = useLocations({
    page: 1,
    page_size: 100,
    warehouse_id: order.warehouse_id,
    special_purpose: "DISPATCH",
    is_active: true,
  })
  // Solo ubicaciones de despacho activas que admiten ingresos.
  const stagingOptions = (locations.data?.items ?? [])
    .filter((location) => location.is_active && !location.inbound_blocked)
    .map((location) => ({ value: location.id, label: locationLabel(location) }))
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { staging_location_id: "" },
  })

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      // El operador se asigna después, en el detalle de la preparación (los candidatos dependen
      // de la preparación: `GET /picking-orders/{id}/assignable-users`).
      const picking = await create.mutateAsync({
        staging_location_id: values.staging_location_id,
      })
      onDone()
      void navigate(`/preparacion/${picking.id}`)
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: ["staging_location_id"],
          codeFields: {
            location_inbound_blocked: "staging_location_id",
            invalid_staging_location: "staging_location_id",
          },
        })
      )
    }
  })

  return (
    <Form {...form}>
      <form
        noValidate
        onSubmit={onSubmit}
        className="flex flex-col gap-4"
        aria-label="Nueva orden de preparación"
      >
        <FormErrorAlert message={formError} title="No se pudo crear la orden de preparación" />
        <SelectField
          control={form.control}
          name="staging_location_id"
          label="Ubicación de despacho"
          required
          placeholder={
            locations.isPending
              ? "Cargando ubicaciones…"
              : stagingOptions.length === 0
                ? "El depósito no tiene ubicaciones de despacho disponibles"
                : "Elegí la ubicación"
          }
          options={stagingOptions}
          description="Ubicación especial de despacho del depósito, donde queda lo preparado."
        />
        <p className="text-sm text-muted-foreground">
          Después de crearla vas a poder asignarle un operador desde su detalle.
        </p>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={create.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={create.isPending}>
            {create.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Crear orden de preparación
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Crea una orden de preparación con lo reservado y no preparado del pedido. */
export function CreatePickingDialog({
  order,
  open,
  onOpenChange,
}: {
  order: Order
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Preparar {order.number}</DialogTitle>
            <DialogDescription>
              Se arma una línea por cada asignación de reserva pendiente de preparar, ordenadas por
              ubicación para el recorrido.
            </DialogDescription>
          </DialogHeader>
          <CreatePickingForm order={order} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
