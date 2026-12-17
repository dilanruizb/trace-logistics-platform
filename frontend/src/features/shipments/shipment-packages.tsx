import { Package as PackageIcon, Pencil, Plus, Trash2 } from "lucide-react"

import { EmptyState } from "@/components/data-states"
import { Button } from "@/components/ui/button"
import { PACKAGE_TYPE_LABELS, formatWeight } from "@/lib/shipment-labels"
import { formatQuantity } from "@/lib/quantity"
import type { ShipmentPackage } from "@/types/shipments"

function dimensions(pack: ShipmentPackage): string | null {
  if (!pack.length_cm || !pack.width_cm || !pack.height_cm) return null
  const volume = pack.volume_m3 ? ` · ${Number(pack.volume_m3).toLocaleString("es-AR")} m³` : ""
  return `${pack.length_cm} × ${pack.width_cm} × ${pack.height_cm} cm${volume}`
}

/** Paquetes del envío con sus ítems; con `onEdit`/`onRemove`/`onAdd` permite armarlos. */
export function ShipmentPackages({
  packages,
  onAdd,
  onEdit,
  onRemove,
}: {
  packages: ShipmentPackage[]
  onAdd?: () => void
  onEdit?: (pack: ShipmentPackage) => void
  onRemove?: (pack: ShipmentPackage) => void
}) {
  return (
    <div className="flex flex-col gap-4">
      {packages.length === 0 ? (
        <EmptyState icon={PackageIcon} title="El envío todavía no tiene paquetes." />
      ) : (
        <ul className="flex flex-col gap-3" aria-label="Paquetes">
          {packages.map((pack) => (
            <li
              key={pack.id}
              aria-label={`Paquete ${pack.number}`}
              className="flex flex-col gap-3 rounded-lg border p-4"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="flex min-w-0 flex-col gap-0.5">
                  <p className="font-mono font-medium">{pack.number}</p>
                  <p className="text-xs text-muted-foreground">
                    {PACKAGE_TYPE_LABELS[pack.package_type] ?? pack.package_type} ·{" "}
                    {formatWeight(pack.weight_kg)}
                    {dimensions(pack) && ` · ${dimensions(pack)}`}
                    {pack.label && ` · ${pack.label}`}
                  </p>
                </div>
                {(onEdit || onRemove) && (
                  <div className="flex gap-2">
                    {onEdit && (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => onEdit(pack)}
                        aria-label={`Editar ${pack.number}`}
                      >
                        <Pencil aria-hidden="true" />
                        Editar
                      </Button>
                    )}
                    {onRemove && (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => onRemove(pack)}
                        aria-label={`Quitar ${pack.number}`}
                      >
                        <Trash2 aria-hidden="true" />
                        Quitar
                      </Button>
                    )}
                  </div>
                )}
              </div>
              <ul className="flex flex-col divide-y text-sm" aria-label={`Ítems de ${pack.number}`}>
                {pack.items.map((item) => (
                  <li key={item.id} className="flex flex-wrap justify-between gap-2 py-1.5">
                    <span className="min-w-0">
                      <span className="font-mono">{item.product_sku}</span> — {item.product_name}
                      {(item.lot_code || item.serial_number) && (
                        <span className="block font-mono text-xs text-muted-foreground">
                          {item.lot_code && `Lote ${item.lot_code}`}
                          {item.serial_number && `Serie ${item.serial_number}`}
                        </span>
                      )}
                    </span>
                    <span className="tabular-nums">{formatQuantity(item.quantity)}</span>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}
      {onAdd && (
        <Button variant="outline" className="w-fit" onClick={onAdd}>
          <Plus aria-hidden="true" />
          Agregar paquete
        </Button>
      )}
    </div>
  )
}
