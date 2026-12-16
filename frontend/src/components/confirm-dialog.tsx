import { LoaderCircle, TriangleAlert } from "lucide-react"
import { useState, type ReactNode } from "react"

import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Button } from "@/components/ui/button"
import { describeMutationError } from "@/lib/form-errors"

/** Acción crítica a confirmar (desactivar, cambiar de estado, transferir...). */
export interface ConfirmRequest {
  title: string
  description: ReactNode
  confirmLabel: string
  destructive?: boolean
  /** Ejecuta la acción. Si falla, el diálogo queda abierto y muestra el error. */
  onConfirm: () => Promise<unknown>
}

function ConfirmBody({ request, onClose }: { request: ConfirmRequest; onClose: () => void }) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const confirm = async () => {
    setPending(true)
    setError(null)
    try {
      await request.onConfirm()
      onClose()
    } catch (caught) {
      setError(describeMutationError(caught))
      setPending(false)
    }
  }

  return (
    <AlertDialogContent>
      <AlertDialogHeader>
        <AlertDialogTitle>{request.title}</AlertDialogTitle>
        <AlertDialogDescription>{request.description}</AlertDialogDescription>
      </AlertDialogHeader>
      {error && (
        <p role="alert" className="flex items-start gap-2 text-sm text-destructive">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          {error}
        </p>
      )}
      <AlertDialogFooter>
        <AlertDialogCancel disabled={pending}>Cancelar</AlertDialogCancel>
        <Button
          variant={request.destructive ? "destructive" : "default"}
          onClick={() => void confirm()}
          disabled={pending}
        >
          {pending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
          {request.confirmLabel}
        </Button>
      </AlertDialogFooter>
    </AlertDialogContent>
  )
}

/** Diálogo de confirmación para acciones críticas. Abierto mientras `request` no sea `null`. */
export function ConfirmDialog({
  request,
  onClose,
}: {
  request: ConfirmRequest | null
  onClose: () => void
}) {
  return (
    <AlertDialog open={request !== null} onOpenChange={(open) => !open && onClose()}>
      {request && <ConfirmBody key={request.title} request={request} onClose={onClose} />}
    </AlertDialog>
  )
}
