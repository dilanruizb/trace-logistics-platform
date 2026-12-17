import { useId } from "react"

import { Checkbox } from "@/components/ui/checkbox"
import { Label } from "@/components/ui/label"
import { compatibleShipments } from "@/features/shipments/shipment-rules"
import { useShipments } from "@/features/shipments/use-shipments"
import { formatWeight } from "@/lib/shipment-labels"

/**
 * Envíos preparados (READY) del mismo depósito y transportista, sin despacho, para elegir
 * cuáles incluir. Solo lista los compatibles; el backend vuelve a validar
 * (`409 shipment_not_dispatchable`).
 */
export function ShipmentPicker({
  warehouseId,
  carrierId,
  selected,
  excludeIds = [],
  onChange,
}: {
  warehouseId: string
  carrierId: string
  selected: readonly string[]
  excludeIds?: readonly string[]
  onChange: (ids: string[]) => void
}) {
  const baseId = useId()
  const enabled = warehouseId !== "" && carrierId !== ""
  const query = useShipments(
    {
      page: 1,
      page_size: 100,
      status: "READY",
      warehouse_id: warehouseId || undefined,
      carrier_id: carrierId || undefined,
    },
    { enabled }
  )
  if (!enabled) {
    return (
      <p className="text-sm text-muted-foreground">
        Elegí el depósito y el transportista para ver los envíos preparados.
      </p>
    )
  }
  if (query.isPending) {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Cargando envíos preparados…
      </p>
    )
  }
  if (query.isError) {
    return (
      <p role="alert" className="text-sm text-destructive">
        No se pudieron cargar los envíos preparados.
      </p>
    )
  }
  const available = compatibleShipments(query.data.items, warehouseId, carrierId).filter(
    (shipment) => !excludeIds.includes(shipment.id)
  )
  if (available.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        No hay envíos preparados de este depósito y transportista.
      </p>
    )
  }
  return (
    <ul
      className="flex max-h-64 flex-col divide-y overflow-y-auto rounded-md border"
      aria-label="Envíos preparados"
    >
      {available.map((shipment) => {
        const id = `${baseId}-${shipment.id}`
        const checked = selected.includes(shipment.id)
        return (
          <li key={shipment.id} className="flex items-start gap-3 px-3 py-2">
            <Checkbox
              id={id}
              checked={checked}
              onCheckedChange={(value) =>
                onChange(
                  value === true
                    ? [...selected, shipment.id]
                    : selected.filter((current) => current !== shipment.id)
                )
              }
            />
            <Label htmlFor={id} className="flex min-w-0 flex-col items-start gap-0.5 font-normal">
              <span>
                <span className="font-mono font-medium">{shipment.number}</span> · Pedido{" "}
                {shipment.order_number}
              </span>
              <span className="text-xs text-muted-foreground">
                {shipment.customer_name} · {shipment.packages_count} paquetes ·{" "}
                {formatWeight(shipment.total_weight_kg)}
              </span>
            </Label>
          </li>
        )
      })}
    </ul>
  )
}
