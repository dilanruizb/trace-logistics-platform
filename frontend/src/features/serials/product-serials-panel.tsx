import { Hash, Plus } from "lucide-react"
import { useState } from "react"

import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import {
  ReasonDialog,
  type ReasonRequest,
  type StatusChangeRequest,
} from "@/components/reason-dialog"
import { EmptyState, QueryError } from "@/components/data-states"
import { PaginationBar } from "@/components/pagination-bar"
import { Button } from "@/components/ui/button"
import { useAuth } from "@/features/auth/auth-context"
import { useCanReleaseLots } from "@/features/lots/use-lots"
import { SerialFormDialog } from "@/features/serials/serial-form-dialog"
import { serialStatusRequest } from "@/features/serials/serial-status"
import { SerialsTable } from "@/features/serials/serials-table"
import { useSerials, useSaveSerial } from "@/features/serials/use-serials"
import type { Serial } from "@/types/serials"
import type { Product } from "@/types/products"

/** Números de serie de un producto (dentro de su detalle). */
export function ProductSerialsPanel({ product }: { product: Product }) {
  const { hasPermission } = useAuth()
  const canManage = hasPermission("lots.manage")
  const [page, setPage] = useState(1)
  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useSerials({
    product_id: product.id,
    page,
    page_size: 10,
  })
  const save = useSaveSerial()
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<Serial | null>(null)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)
  const [reason, setReason] = useState<ReasonRequest | null>(null)
  const canRelease = useCanReleaseLots()
  const openStatusChange = (change: StatusChangeRequest) => {
    if (change.kind === "reason") setReason(change.request)
    else setConfirm(change.request)
  }
  const items = data?.items ?? []
  const canCreate = canManage && product.tracking_type === "SERIAL"

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-sm text-muted-foreground">
          {product.tracking_type === "SERIAL"
            ? "Seguimiento por número de serie."
            : "El producto no tiene seguimiento por número de serie."}
        </p>
        {canCreate && (
          <Button size="sm" onClick={() => setCreating(true)} disabled={!product.is_active}>
            <Plus aria-hidden="true" />
            Nuevo número de serie
          </Button>
        )}
      </div>
      {isError ? (
        <QueryError
          title="No se pudieron cargar los números de serie."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      ) : !isPending && items.length === 0 ? (
        <EmptyState icon={Hash} title="El producto no tiene números de serie." />
      ) : (
        <div className="rounded-md border">
          <SerialsTable
            serials={items}
            loading={isPending}
            stale={isPlaceholderData}
            hideProduct
            canManage={canManage}
            canRelease={canRelease}
            onEdit={setEditing}
            onStatus={(serial, next) =>
              openStatusChange(serialStatusRequest(serial, next, save.mutateAsync))
            }
          />
        </div>
      )}
      {data && data.pages > 1 && (
        <PaginationBar
          page={data.page}
          pages={data.pages}
          pageSize={data.page_size}
          total={data.total}
          onPageChange={setPage}
          disabled={isFetching}
        />
      )}
      <SerialFormDialog open={creating} onOpenChange={setCreating} product={product} />
      <SerialFormDialog
        open={editing !== null}
        onOpenChange={(open) => !open && setEditing(null)}
        serial={editing ?? undefined}
      />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
    </div>
  )
}
