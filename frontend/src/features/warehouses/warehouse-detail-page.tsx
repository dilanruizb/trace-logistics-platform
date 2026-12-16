import { ArrowLeft, Pencil, Plus, Power, PowerOff } from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router"

import { ActiveBadge } from "@/components/active-badge"
import { AuditCard } from "@/components/audit-info"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { LocationActions } from "@/features/locations/location-actions"
import { LocationFormDialog } from "@/features/locations/location-form-dialog"
import { LocationTree } from "@/features/locations/location-tree"
import { locationLabel, useLocation } from "@/features/locations/use-locations"
import { WarehouseFormDialog } from "@/features/warehouses/warehouse-form-dialog"
import { warehouseStatusRequest } from "@/features/warehouses/warehouse-status"
import {
  useSetWarehouseActive,
  useWarehouse,
  useWarehouseAccess,
} from "@/features/warehouses/use-warehouses"
import type { Location } from "@/types/locations"

type LocationDialog =
  { mode: "create"; parent?: Location } | { mode: "edit"; location: Location } | null

export function WarehouseDetailPage() {
  const { warehouseId = "" } = useParams()
  const access = useWarehouseAccess()
  const {
    data: warehouse,
    error,
    isPending,
    isError,
    isFetching,
    refetch,
  } = useWarehouse(warehouseId)
  const defaultLocation = useLocation(warehouse?.settings.default_receiving_location_id)
  const setActive = useSetWarehouseActive()
  const [editing, setEditing] = useState(false)
  const [locationDialog, setLocationDialog] = useState<LocationDialog>(null)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/depositos">
        <ArrowLeft aria-hidden="true" />
        Depósitos
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando depósito…
        </span>
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-48 w-full" />
      </div>
    )
  }
  if (isError) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <QueryError
          title="No se pudo cargar el depósito."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-2xl font-semibold tracking-tight">{warehouse.name}</h1>
            <ActiveBadge active={warehouse.is_active} />
          </div>
          <p className="font-mono text-sm text-muted-foreground">{warehouse.code}</p>
        </div>
        {access.canManage && (
          <div className="flex shrink-0 flex-wrap items-center gap-2">
            <Button variant="outline" onClick={() => setEditing(true)}>
              <Pencil aria-hidden="true" />
              Editar
            </Button>
            <Button
              variant={warehouse.is_active ? "outline" : "default"}
              onClick={() => setConfirm(warehouseStatusRequest(warehouse, setActive.mutateAsync))}
            >
              {warehouse.is_active ? <PowerOff aria-hidden="true" /> : <Power aria-hidden="true" />}
              {warehouse.is_active ? "Desactivar" : "Reactivar"}
            </Button>
          </div>
        )}
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Datos del depósito</CardTitle>
          </CardHeader>
          <CardContent>
            <DetailList
              items={[
                { label: "Código", value: <span className="font-mono">{warehouse.code}</span> },
                { label: "Nombre", value: warehouse.name },
                { label: "Dirección", value: warehouse.address, wide: true },
                { label: "Ciudad", value: warehouse.city },
                { label: "Provincia", value: warehouse.province },
                { label: "País", value: warehouse.country_code },
                {
                  label: "Ubicaciones",
                  value: warehouse.locations_count.toLocaleString("es-AR"),
                },
                {
                  label: "Ubicación de recepción por defecto",
                  value: defaultLocation.data
                    ? locationLabel(defaultLocation.data)
                    : warehouse.settings.default_receiving_location_id
                      ? "Configurada"
                      : null,
                },
                { label: "Observaciones", value: warehouse.settings.notes, wide: true },
              ]}
            />
          </CardContent>
        </Card>
        <AuditCard record={warehouse} />
      </div>

      <Card className="gap-4">
        <CardHeader className="flex flex-row items-center justify-between gap-3">
          <CardTitle className="text-base">Ubicaciones</CardTitle>
          {access.canManage && warehouse.is_active && (
            <Button size="sm" onClick={() => setLocationDialog({ mode: "create" })}>
              <Plus aria-hidden="true" />
              Nueva ubicación
            </Button>
          )}
        </CardHeader>
        <CardContent>
          <LocationTree
            warehouseId={warehouse.id}
            renderActions={(location) =>
              access.canManage ? (
                <LocationActions
                  location={location}
                  onEdit={(target) => setLocationDialog({ mode: "edit", location: target })}
                  onAddChild={(parent) => setLocationDialog({ mode: "create", parent })}
                  onConfirm={setConfirm}
                />
              ) : null
            }
          />
        </CardContent>
      </Card>

      <WarehouseFormDialog open={editing} onOpenChange={setEditing} warehouse={warehouse} />
      <LocationFormDialog
        open={locationDialog !== null}
        onOpenChange={(open) => !open && setLocationDialog(null)}
        warehouseId={warehouse.id}
        location={locationDialog?.mode === "edit" ? locationDialog.location : undefined}
        parent={locationDialog?.mode === "create" ? locationDialog.parent : undefined}
      />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
    </div>
  )
}
