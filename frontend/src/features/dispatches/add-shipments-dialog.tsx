import { LoaderCircle } from "lucide-react"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { ShipmentPicker } from "@/features/dispatches/shipment-picker"
import { useAddDispatchShipments } from "@/features/dispatches/use-dispatches"
import { describeMutationError } from "@/lib/form-errors"
import type { Dispatch } from "@/types/shipments"

function Body({ dispatch, onDone }: { dispatch: Dispatch; onDone: () => void }) {
  const [selected, setSelected] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const add = useAddDispatchShipments(dispatch.id)
  return (
    <div className="flex flex-col gap-4">
      <ShipmentPicker
        warehouseId={dispatch.warehouse_id}
        carrierId={dispatch.carrier_id}
        selected={selected}
        excludeIds={dispatch.shipments.map((shipment) => shipment.id)}
        onChange={setSelected}
      />
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone} disabled={add.isPending}>
          Cancelar
        </Button>
        <Button
          type="button"
          disabled={add.isPending || selected.length === 0}
          onClick={async () => {
            setError(null)
            try {
              await add.mutateAsync(selected)
              onDone()
            } catch (caught) {
              setError(describeMutationError(caught))
            }
          }}
        >
          {add.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
          Agregar envíos
        </Button>
      </DialogFooter>
    </div>
  )
}

export function AddShipmentsDialog({
  dispatch,
  open,
  onOpenChange,
}: {
  dispatch: Dispatch
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>Agregar envíos a {dispatch.number}</DialogTitle>
            <DialogDescription>
              Solo envíos preparados de {dispatch.warehouse_code} y {dispatch.carrier_name}.
            </DialogDescription>
          </DialogHeader>
          <Body dispatch={dispatch} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
