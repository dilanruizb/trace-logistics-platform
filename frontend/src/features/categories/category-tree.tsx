import { ChevronDown, ChevronRight, FolderTree } from "lucide-react"
import { useState, type ReactNode } from "react"

import { ActiveBadge } from "@/components/active-badge"
import { EmptyState, QueryError } from "@/components/data-states"
import { ToneBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { useCategoryTree } from "@/features/categories/use-categories"
import type { Category, CategoryNode } from "@/types/categories"

interface TreeProps {
  customerId?: string
  isActive?: boolean
  renderActions: (category: Category) => ReactNode
}

function TreeItem({
  node,
  renderActions,
}: {
  node: CategoryNode
  renderActions: TreeProps["renderActions"]
}) {
  const [expanded, setExpanded] = useState(node.depth < 1)
  const hasChildren = node.children.length > 0

  return (
    <li role="treeitem" aria-expanded={hasChildren ? expanded : undefined} aria-label={node.name}>
      <div
        className="flex items-center gap-2 rounded-md py-1.5 pr-2 hover:bg-muted/50"
        style={{ paddingLeft: `${node.depth * 1.25 + 0.25}rem` }}
      >
        {hasChildren ? (
          <Button
            variant="ghost"
            size="icon-xs"
            onClick={() => setExpanded((value) => !value)}
            aria-label={expanded ? `Contraer ${node.name}` : `Expandir ${node.name}`}
          >
            {expanded ? <ChevronDown aria-hidden="true" /> : <ChevronRight aria-hidden="true" />}
          </Button>
        ) : (
          <span className="size-6" aria-hidden="true" />
        )}
        <span className="min-w-0 truncate font-medium">{node.name}</span>
        {node.customer_id === null ? (
          <ToneBadge tone="info">General</ToneBadge>
        ) : (
          <ToneBadge tone="neutral" className="max-w-48 truncate">
            {node.customer_name}
          </ToneBadge>
        )}
        {!node.is_active && <ActiveBadge active={false} />}
        <div className="ml-auto">{renderActions(node)}</div>
      </div>
      {hasChildren && expanded && (
        <ul role="group">
          {node.children.map((child) => (
            <TreeItem key={child.id} node={child} renderActions={renderActions} />
          ))}
        </ul>
      )}
    </li>
  )
}

/** Vista de árbol de categorías (`GET /categories/tree`). */
export function CategoryTree({ customerId, isActive, renderActions }: TreeProps) {
  const { data, error, isPending, isError, isFetching, refetch } = useCategoryTree({
    customer_id: customerId,
    is_active: isActive,
  })

  if (isPending) {
    return (
      <div className="flex flex-col gap-2 p-4">
        <span role="status" className="sr-only">
          Cargando árbol de categorías…
        </span>
        {Array.from({ length: 4 }, (_, index) => (
          <Skeleton key={index} className="h-6 w-64" />
        ))}
      </div>
    )
  }
  if (isError) {
    return (
      <div className="p-4">
        <QueryError
          title="No se pudo cargar el árbol de categorías."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }
  if (data.length === 0) {
    return <EmptyState icon={FolderTree} title="No hay categorías para mostrar." />
  }
  return (
    <ul role="tree" aria-label="Árbol de categorías" className="flex flex-col p-2">
      {data.map((node) => (
        <TreeItem key={node.id} node={node} renderActions={renderActions} />
      ))}
    </ul>
  )
}
