import { ArrowLeft, ArrowRightLeft, Pencil, Power, PowerOff } from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router"

import { ActiveBadge } from "@/components/active-badge"
import { AuditCard } from "@/components/audit-info"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { TrajectoryButton } from "@/features/traceability/trace-links"
import { Can } from "@/features/auth/can"
import { IdentifiersSection } from "@/features/identifiers/identifiers-section"
import { ProductLotsPanel } from "@/features/lots/product-lots-panel"
import { ProductFormDialog } from "@/features/products/product-form-dialog"
import { productStatusRequest } from "@/features/products/product-status"
import { TransferOwnerDialog } from "@/features/products/transfer-owner-dialog"
import { useProduct, useSetProductActive } from "@/features/products/use-products"
import { ProductSerialsPanel } from "@/features/serials/product-serials-panel"
import { formatDecimal, TRACKING_LABELS, UNIT_LABELS } from "@/lib/catalog-labels"

export function ProductDetailPage() {
  const { productId = "" } = useParams()
  const { data: product, error, isPending, isError, isFetching, refetch } = useProduct(productId)
  const setActive = useSetProductActive()
  const [editing, setEditing] = useState(false)
  const [transferring, setTransferring] = useState(false)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/productos">
        <ArrowLeft aria-hidden="true" />
        Productos
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando producto…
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
          title="No se pudo cargar el producto."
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
            <h1 className="text-2xl font-semibold tracking-tight">{product.name}</h1>
            <ActiveBadge active={product.is_active} />
          </div>
          <p className="text-sm text-muted-foreground">
            <span className="font-mono">{product.sku}</span> · {product.customer_name}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <TrajectoryButton subject="product" id={product.id} />
          <Can permission="products.update">
            <Button variant="outline" onClick={() => setEditing(true)}>
              <Pencil aria-hidden="true" />
              Editar
            </Button>
          </Can>
          <Can permission="products.transfer_owner">
            <Button variant="outline" onClick={() => setTransferring(true)}>
              <ArrowRightLeft aria-hidden="true" />
              Transferir propietario
            </Button>
          </Can>
          <Can permission="products.disable">
            <Button
              variant={product.is_active ? "outline" : "default"}
              onClick={() => setConfirm(productStatusRequest(product, setActive.mutateAsync))}
            >
              {product.is_active ? <PowerOff aria-hidden="true" /> : <Power aria-hidden="true" />}
              {product.is_active ? "Desactivar" : "Reactivar"}
            </Button>
          </Can>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div className="flex flex-col gap-6">
          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="text-base">Datos del producto</CardTitle>
            </CardHeader>
            <CardContent>
              <DetailList
                items={[
                  { label: "SKU", value: <span className="font-mono">{product.sku}</span> },
                  { label: "Cliente propietario", value: product.customer_name },
                  { label: "Marca", value: product.brand },
                  { label: "Modelo", value: product.model },
                  { label: "Categoría", value: product.category_path },
                  {
                    label: "Código interno",
                    value: product.internal_code && (
                      <span className="font-mono">{product.internal_code}</span>
                    ),
                  },
                  {
                    label: "Unidad de medida",
                    value: UNIT_LABELS[product.unit_of_measure] ?? product.unit_of_measure,
                  },
                  {
                    label: "Seguimiento",
                    value: (
                      <span className="flex flex-wrap items-center gap-2">
                        {TRACKING_LABELS[product.tracking_type]}
                        {product.requires_expiration && (
                          <Badge variant="outline">Con vencimiento</Badge>
                        )}
                      </span>
                    ),
                  },
                  { label: "Descripción", value: product.description, wide: true },
                ]}
              />
            </CardContent>
          </Card>
          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="text-base">Peso y dimensiones</CardTitle>
            </CardHeader>
            <CardContent>
              <DetailList
                className="sm:grid-cols-3"
                items={[
                  { label: "Peso", value: formatDecimal(product.weight_kg, "kg") },
                  { label: "Largo", value: formatDecimal(product.length_cm, "cm") },
                  { label: "Ancho", value: formatDecimal(product.width_cm, "cm") },
                  { label: "Alto", value: formatDecimal(product.height_cm, "cm") },
                  { label: "Volumen", value: formatDecimal(product.volume_m3, "m³") },
                ]}
              />
            </CardContent>
          </Card>
        </div>
        <AuditCard record={product} />
      </div>

      <Card className="gap-4">
        <CardContent>
          <Tabs defaultValue="identifiers">
            <TabsList aria-label="Secciones del producto">
              <TabsTrigger value="identifiers">
                Identificadores ({product.identifiers_count})
              </TabsTrigger>
              <TabsTrigger value="lots">Lotes ({product.lots_count})</TabsTrigger>
              <TabsTrigger value="serials">Series ({product.serials_count})</TabsTrigger>
            </TabsList>
            <TabsContent value="identifiers" className="pt-2">
              <IdentifiersSection product={product} />
            </TabsContent>
            <TabsContent value="lots" className="pt-2">
              <ProductLotsPanel product={product} />
            </TabsContent>
            <TabsContent value="serials" className="pt-2">
              <ProductSerialsPanel product={product} />
            </TabsContent>
          </Tabs>
        </CardContent>
      </Card>

      <ProductFormDialog open={editing} onOpenChange={setEditing} product={product} />
      <TransferOwnerDialog product={product} open={transferring} onOpenChange={setTransferring} />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
    </div>
  )
}
