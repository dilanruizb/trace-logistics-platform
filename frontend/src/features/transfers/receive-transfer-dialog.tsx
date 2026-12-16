import { LoaderCircle, TriangleAlert } from "lucide-react"
import { useId, useState } from "react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { useLocationOptions } from "@/features/locations/use-locations"
import { useReceiveTransfer } from "@/features/transfers/use-transfers"
import { describeMutationError } from "@/lib/form-errors"
import type { Transfer } from "@/types/transfers"

function ReceiveForm({ transfer, onDone }: { transfer: Transfer; onDone: () => void }) {
  const selectId = useId()
  const [locationId, setLocationId] = useState(transfer.to_location_id)
  const [error, setError] = useState<string | null>(null)
  const locations = useLocationOptions({
    warehouseId: transfer.to_warehouse_id,
    storableOnly: true,
    onlyOperable: true,
  })
  const receive = useReceiveTransfer()
  const options = locations.options.some((option) => option.value === transfer.to_location_id)
    ? locations.options
    : [{ value: transfer.to_location_id, label: transfer.to_location_code }, ...locations.options]

  const submit = async () => {
    setError(null)
    try {
      await receive.mutateAsync({
        id: transfer.id,
        locationId: locationId === transfer.to_location_id ? undefined : locationId,
      })
      onDone()
    } catch (caught) {
      setError(describeMutationError(caught))
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <Label htmlFor={selectId}>Ubicación de recepción</Label>
        <NativeSelect
          id={selectId}
          value={locationId}
          onChange={(event) => setLocationId(event.target.value)}
        >
          {options.map((option) => (
            <NativeSelectOption key={option.value} value={option.value}>
              {option.label}
            </NativeSelectOption>
          ))}
        </NativeSelect>
        <p className="text-xs text-muted-foreground">
          Por defecto, la ubicación de destino de la transferencia (depósito{" "}
          {transfer.to_warehouse_code}).
        </p>
      </div>
      {error && (
        <p role="alert" className="flex items-start gap-2 text-sm text-destructive">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          {error}
        </p>
      )}
      <DialogFooter>
        <Button variant="outline" onClick={onDone} disabled={receive.isPending}>
          Cancelar
        </Button>
        <Button onClick={() => void submit()} disabled={receive.isPending}>
          {receive.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
          Recibir
        </Button>
      </DialogFooter>
    </div>
  )
}

/** Recepción de una transferencia en tránsito: la mercadería pasa a disponible en el destino. */
export function ReceiveTransferDialog({
  transfer,
  open,
  onOpenChange,
}: {
  transfer: Transfer
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Recibir transferencia {transfer.number}</DialogTitle>
          <DialogDescription>
            La mercadería en tránsito pasa a disponible en la ubicación elegida.
          </DialogDescription>
        </DialogHeader>
        {open && <ReceiveForm transfer={transfer} onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}
