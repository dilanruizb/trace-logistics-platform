import { Barcode, MoreHorizontal, Plus, Power, PowerOff, QrCode, Star } from "lucide-react"
import { useState } from "react"

import { ActiveBadge } from "@/components/active-badge"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { ToneBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useAuth } from "@/features/auth/auth-context"
import { IdentifierFormDialog } from "@/features/identifiers/identifier-form-dialog"
import { IdentifierQr } from "@/features/identifiers/identifier-qr"
import { useProductIdentifiers, useUpdateIdentifier } from "@/features/identifiers/use-identifiers"
import { BARCODE_FORMAT_LABELS, IDENTIFIER_TYPE_LABELS } from "@/lib/catalog-labels"
import type { ProductIdentifier } from "@/types/identifiers"
import type { Product } from "@/types/products"

/** Identificadores del producto: alta, principal, activar/desactivar y QR. */
export function IdentifiersSection({ product }: { product: Product }) {
  const { hasPermission } = useAuth()
  const canManage = hasPermission("identifiers.manage")
  const { data, error, isPending, isError, isFetching, refetch } = useProductIdentifiers(product.id)
  const update = useUpdateIdentifier(product.id)
  const [creating, setCreating] = useState(false)
  const [qr, setQr] = useState<ProductIdentifier | null>(null)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)
  const identifiers = data ?? []

  const askToggle = (identifier: ProductIdentifier) => {
    const activate = !identifier.is_active
    setConfirm({
      title: activate
        ? `¿Reactivar el identificador ${identifier.value}?`
        : `¿Desactivar el identificador ${identifier.value}?`,
      description: activate
        ? "El código volverá a identificar al producto en las búsquedas y escaneos."
        : "El código dejará de identificar al producto en nuevos escaneos. No se borra: queda en el historial.",
      confirmLabel: activate ? "Reactivar" : "Desactivar",
      destructive: !activate,
      onConfirm: () => update.mutateAsync({ id: identifier.id, body: { is_active: activate } }),
    })
  }

  const askPrimary = (identifier: ProductIdentifier) =>
    setConfirm({
      title: `¿Marcar ${identifier.value} como identificador principal?`,
      description: "El identificador principal actual dejará de serlo.",
      confirmLabel: "Marcar como principal",
      onConfirm: () => update.mutateAsync({ id: identifier.id, body: { is_primary: true } }),
    })

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-sm text-muted-foreground">
          Códigos de barras existentes, códigos internos y QR generados por TRACE.
        </p>
        {canManage && (
          <Button
            size="sm"
            onClick={() => setCreating(true)}
            disabled={!product.is_active}
            title={product.is_active ? undefined : "El producto está inactivo."}
          >
            <Plus aria-hidden="true" />
            Nuevo identificador
          </Button>
        )}
      </div>

      {isError ? (
        <QueryError
          title="No se pudieron cargar los identificadores."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      ) : !isPending && identifiers.length === 0 ? (
        <EmptyState icon={Barcode} title="El producto no tiene identificadores." />
      ) : (
        <div className="rounded-md border">
          <Table aria-label="Identificadores" aria-busy={isPending}>
            <TableHeader className="bg-muted/40">
              <TableRow className="hover:bg-transparent">
                <TableHead className="px-4">Tipo</TableHead>
                <TableHead className="px-4">Valor</TableHead>
                <TableHead className="px-4">Estado</TableHead>
                <TableHead className="px-4">
                  <span className="sr-only">Acciones</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {isPending ? (
                <TableSkeletonRows columns={4} rows={2} />
              ) : (
                identifiers.map((identifier) => (
                  <TableRow key={identifier.id}>
                    <TableCell className="px-4 py-3">
                      <div className="flex flex-col gap-0.5">
                        <span>{IDENTIFIER_TYPE_LABELS[identifier.identifier_type]}</span>
                        {identifier.barcode_format && (
                          <span className="text-xs text-muted-foreground">
                            {BARCODE_FORMAT_LABELS[identifier.barcode_format]}
                          </span>
                        )}
                      </div>
                    </TableCell>
                    <TableCell className="px-4 py-3">
                      <div className="flex items-center gap-3">
                        {identifier.identifier_type === "QR" && (
                          <button
                            type="button"
                            className="rounded-md outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
                            onClick={() => setQr(identifier)}
                            aria-label={`Ampliar QR ${identifier.value}`}
                          >
                            <IdentifierQr value={identifier.value} size={40} />
                          </button>
                        )}
                        <span className="font-mono text-xs">{identifier.value}</span>
                        {identifier.is_primary && <ToneBadge tone="info">Principal</ToneBadge>}
                      </div>
                    </TableCell>
                    <TableCell className="px-4 py-3">
                      <ActiveBadge active={identifier.is_active} />
                    </TableCell>
                    <TableCell className="px-4 py-3 text-right">
                      {(canManage || identifier.identifier_type === "QR") && (
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button
                              variant="ghost"
                              size="icon-sm"
                              aria-label={`Acciones para ${identifier.value}`}
                            >
                              <MoreHorizontal aria-hidden="true" />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            {identifier.identifier_type === "QR" && (
                              <DropdownMenuItem onSelect={() => setQr(identifier)}>
                                <QrCode aria-hidden="true" />
                                Ver QR
                              </DropdownMenuItem>
                            )}
                            {canManage && !identifier.is_primary && identifier.is_active && (
                              <DropdownMenuItem onSelect={() => askPrimary(identifier)}>
                                <Star aria-hidden="true" />
                                Marcar como principal
                              </DropdownMenuItem>
                            )}
                            {canManage && (
                              <DropdownMenuItem
                                variant={identifier.is_active ? "destructive" : "default"}
                                onSelect={() => askToggle(identifier)}
                              >
                                {identifier.is_active ? (
                                  <PowerOff aria-hidden="true" />
                                ) : (
                                  <Power aria-hidden="true" />
                                )}
                                {identifier.is_active ? "Desactivar" : "Reactivar"}
                              </DropdownMenuItem>
                            )}
                          </DropdownMenuContent>
                        </DropdownMenu>
                      )}
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        </div>
      )}

      <IdentifierFormDialog productId={product.id} open={creating} onOpenChange={setCreating} />
      <Dialog open={qr !== null} onOpenChange={(open) => !open && setQr(null)}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Código QR</DialogTitle>
            <DialogDescription>
              Codifica solo el valor opaco del identificador, sin datos del cliente ni del producto.
            </DialogDescription>
          </DialogHeader>
          {qr && (
            <div className="flex flex-col items-center gap-3">
              <IdentifierQr value={qr.value} size={220} />
              <span className="font-mono text-sm">{qr.value}</span>
            </div>
          )}
        </DialogContent>
      </Dialog>
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
    </div>
  )
}
