import { ChevronDown, ChevronRight, MapPin } from "lucide-react"
import { useState, type ReactNode } from "react"

import { ActiveBadge } from "@/components/active-badge"
import { EmptyState, QueryError } from "@/components/data-states"
import { ToneBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { LocationBlockBadges } from "@/features/locations/location-block-badges"
import { useLocationTree } from "@/features/warehouses/use-warehouses"
import { LOCATION_TYPE_LABELS, SPECIAL_PURPOSE_LABELS } from "@/lib/inventory-labels"
import type { Location, LocationNode } from "@/types/locations"

type RenderActions = (location: Location) => ReactNode

function TreeItem({
  node,
  depth,
  renderActions,
}: {
  node: LocationNode
  depth: number
  renderActions: RenderActions
}) {
  const [expanded, setExpanded] = useState(depth < 1)
  const children = node.children ?? []
  const hasChildren = children.length > 0
  const label = node.name ? `${node.code} — ${node.name}` : node.code

  return (
    <li
      role="treeitem"
      aria-expanded={hasChildren ? expanded : undefined}
      aria-label={node.full_code}
    >
      <div
        className="flex flex-wrap items-center gap-2 rounded-md py-1.5 pr-2 hover:bg-muted/50"
        style={{ paddingLeft: `${depth * 1.25 + 0.25}rem` }}
      >
        {hasChildren ? (
          <Button
            variant="ghost"
            size="icon-xs"
            onClick={() => setExpanded((value) => !value)}
            aria-label={expanded ? `Contraer ${node.full_code}` : `Expandir ${node.full_code}`}
          >
            {expanded ? <ChevronDown aria-hidden="true" /> : <ChevronRight aria-hidden="true" />}
          </Button>
        ) : (
          <span className="size-6" aria-hidden="true" />
        )}
        <span className="min-w-0 truncate font-mono text-sm font-medium">{label}</span>
        <ToneBadge tone="neutral">
          {LOCATION_TYPE_LABELS[node.location_type]}
          {node.special_purpose && ` · ${SPECIAL_PURPOSE_LABELS[node.special_purpose]}`}
        </ToneBadge>
        {node.is_storable && <ToneBadge tone="info">Almacenable</ToneBadge>}
        {node.customer_name && (
          <ToneBadge tone="neutral" className="max-w-48 truncate">
            {node.customer_name}
          </ToneBadge>
        )}
        <LocationBlockBadges location={node} />
        {!node.is_active && <ActiveBadge active={false} />}
        <div className="ml-auto">{renderActions(node)}</div>
      </div>
      {hasChildren && expanded && (
        <ul role="group">
          {children.map((child) => (
            <TreeItem key={child.id} node={child} depth={depth + 1} renderActions={renderActions} />
          ))}
        </ul>
      )}
    </li>
  )
}

/** Árbol de ubicaciones de un depósito (`GET /warehouses/{id}/locations/tree`). */
export function LocationTree({
  warehouseId,
  renderActions,
}: {
  warehouseId: string
  renderActions: RenderActions
}) {
  const { data, error, isPending, isError, isFetching, refetch } = useLocationTree(warehouseId)

  if (isPending) {
    return (
      <div className="flex flex-col gap-2 p-2">
        <span role="status" className="sr-only">
          Cargando ubicaciones…
        </span>
        {Array.from({ length: 4 }, (_, index) => (
          <Skeleton key={index} className="h-6 w-64" />
        ))}
      </div>
    )
  }
  if (isError) {
    return (
      <QueryError
        title="No se pudo cargar el árbol de ubicaciones."
        error={error}
        onRetry={() => void refetch()}
        retrying={isFetching}
      />
    )
  }
  if (data.length === 0) {
    return (
      <EmptyState
        icon={MapPin}
        title="El depósito todavía no tiene ubicaciones."
        description="Creá sectores, pasillos y posiciones para poder guardar mercadería."
      />
    )
  }
  return (
    <ul role="tree" aria-label="Árbol de ubicaciones" className="flex flex-col">
      {data.map((node) => (
        <TreeItem key={node.id} node={node} depth={0} renderActions={renderActions} />
      ))}
    </ul>
  )
}
