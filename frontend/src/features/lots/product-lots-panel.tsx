import { Layers, Plus } from "lucide-react"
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
import { LotFormDialog } from "@/features/lots/lot-form-dialog"
import { lotStatusRequest } from "@/features/lots/lot-status"
import { LotsTable } from "@/features/lots/lots-table"
import { useCanReleaseLots, useLots, useSaveLot } from "@/features/lots/use-lots"
import type { Lot } from "@/types/lots"
import type { Product } from "@/types/products"

/** Lotes de un producto (dentro de su detalle). */
export function ProductLotsPanel({ product }: { product: Product }) {
  const { hasPermission } = useAuth()
  const canManage = hasPermission("lots.manage")
  const [page, setPage] = useState(1)
  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useLots({
    product_id: product.id,
    page,
    page_size: 10,
  })
  const save = useSaveLot()
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<Lot | null>(null)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)
  const [reason, setReason] = useState<ReasonRequest | null>(null)
  const canRelease = useCanReleaseLots()
  const openStatusChange = (change: StatusChangeRequest) => {
    if (change.kind === "reason") setReason(change.request)
    else setConfirm(change.request)
  }
  const items = data?.items ?? []
  const canCreate = canManage && product.tracking_type === "LOT"

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-sm text-muted-foreground">
          {product.tracking_type === "LOT"
            ? product.requires_expiration
              ? "Seguimiento por lote con vencimiento obligatorio."
              : "Seguimiento por lote."
            : "El producto no tiene seguimiento por lote."}
        </p>
        {canCreate && (
          <Button size="sm" onClick={() => setCreating(true)} disabled={!product.is_active}>
            <Plus aria-hidden="true" />
            Nuevo lote
          </Button>
        )}
      </div>
      {isError ? (
        <QueryError
          title="No se pudieron cargar los lotes."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      ) : !isPending && items.length === 0 ? (
        <EmptyState icon={Layers} title="El producto no tiene lotes." />
      ) : (
        <div className="rounded-md border">
          <LotsTable
            lots={items}
            loading={isPending}
            stale={isPlaceholderData}
            hideProduct
            canManage={canManage}
            canRelease={canRelease}
            onEdit={setEditing}
            onStatus={(lot, next) =>
              openStatusChange(lotStatusRequest(lot, next, save.mutateAsync))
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
      <LotFormDialog open={creating} onOpenChange={setCreating} product={product} />
      <LotFormDialog
        open={editing !== null}
        onOpenChange={(open) => !open && setEditing(null)}
        lot={editing ?? undefined}
      />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
    </div>
  )
}
