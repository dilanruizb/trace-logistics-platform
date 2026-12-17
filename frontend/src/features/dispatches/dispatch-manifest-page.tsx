import { ArrowLeft, Printer } from "lucide-react"
import { Link, useParams } from "react-router"

import { QueryError } from "@/components/data-states"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { useDispatchManifest } from "@/features/dispatches/use-dispatches"
import { destinationAddress } from "@/features/requests/request-format"
import { formatDateTime } from "@/lib/format"
import { formatQuantity } from "@/lib/quantity"
import { PACKAGE_TYPE_LABELS, formatWeight } from "@/lib/shipment-labels"

/**
 * Manifiesto imprimible del despacho (`GET /dispatches/{id}/manifest`). Los estilos `print:`
 * ocultan el menú lateral y los controles al imprimir.
 */
export function DispatchManifestPage() {
  const { dispatchId = "" } = useParams()
  const { data, error, isPending, isError, isFetching, refetch } = useDispatchManifest(dispatchId)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit print:hidden">
      <Link to={`/despachos/${dispatchId}`}>
        <ArrowLeft aria-hidden="true" />
        Despacho
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando manifiesto…
        </span>
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-64 w-full" />
      </div>
    )
  }
  if (isError) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <QueryError
          title="No se pudo cargar el manifiesto."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  const { dispatch, carrier, shipments } = data
  return (
    <div className="flex flex-col gap-6 print:gap-4">
      <div className="flex items-center justify-between gap-3 print:hidden">
        {back}
        <Button onClick={() => window.print()}>
          <Printer aria-hidden="true" />
          Imprimir
        </Button>
      </div>
      <article
        aria-label="Manifiesto de despacho"
        className="flex flex-col gap-5 rounded-lg border bg-card p-6 text-card-foreground print:border-0 print:p-0 print:text-black"
      >
        <header className="flex flex-col gap-1 border-b pb-4">
          <p className="text-xs tracking-wide text-muted-foreground uppercase print:text-black">
            Manifiesto de despacho
          </p>
          <h1 className="font-mono text-2xl font-semibold">{dispatch.number}</h1>
          <p className="text-sm">
            Transportista: <strong>{carrier?.name ?? dispatch.carrier_name ?? "—"}</strong>
            {carrier?.tax_id && ` · CUIT ${carrier.tax_id}`}
          </p>
          <p className="text-sm">
            Depósito {dispatch.warehouse_code ?? "—"}
            {dispatch.vehicle_plate && ` · Patente ${dispatch.vehicle_plate}`}
            {dispatch.driver_name && ` · Conductor ${dispatch.driver_name}`}
          </p>
          <p className="text-sm">
            Salida: {formatDateTime(dispatch.dispatched_at ?? dispatch.scheduled_at)}
            {dispatch.responsible && ` · Responsable ${dispatch.responsible.full_name}`}
          </p>
        </header>

        {shipments.map((shipment) => (
          <section
            key={shipment.number}
            aria-label={`Envío ${shipment.number}`}
            className="flex break-inside-avoid flex-col gap-2"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="font-mono text-base font-semibold">{shipment.number}</h2>
              <span className="font-mono text-xs">{shipment.tracking_code}</span>
            </div>
            <p className="text-sm">
              {shipment.destination?.recipient_name ?? "—"}
              {destinationAddress(shipment.destination ?? null) &&
                ` · ${destinationAddress(shipment.destination ?? null)}`}
            </p>
            <p className="text-xs text-muted-foreground print:text-black">
              {shipment.order_number && `Pedido ${shipment.order_number} · `}
              {shipment.customer_name}
              {shipment.packages_count !== undefined && ` · ${shipment.packages_count} paquetes`}
              {shipment.total_weight_kg && ` · ${formatWeight(shipment.total_weight_kg)}`}
            </p>
            {shipment.packages && shipment.packages.length > 0 && (
              <ul className="flex flex-col gap-1 text-sm">
                {shipment.packages.map((pack) => (
                  <li key={pack.number} className="border-l-2 pl-3">
                    <span className="font-mono">{pack.number}</span>
                    {pack.package_type && ` · ${PACKAGE_TYPE_LABELS[pack.package_type]}`}
                    {pack.weight_kg && ` · ${formatWeight(pack.weight_kg)}`}
                    {pack.items && pack.items.length > 0 && (
                      <span className="block text-xs text-muted-foreground print:text-black">
                        {pack.items
                          .map(
                            (item) =>
                              `${formatQuantity(item.quantity)} × ${item.product_sku} ${item.product_name}`
                          )
                          .join("; ")}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        ))}

        <footer className="flex flex-col gap-6 border-t pt-4">
          <p className="text-sm font-medium">
            Total: {data.total_packages ?? dispatch.total_packages ?? "—"} paquetes ·{" "}
            {formatWeight(data.total_weight_kg ?? dispatch.total_weight_kg)}
          </p>
          <div className="grid grid-cols-2 gap-8 pt-8 text-xs">
            <p className="border-t pt-1">Firma y aclaración del depósito</p>
            <p className="border-t pt-1">Firma y aclaración del transportista</p>
          </div>
        </footer>
      </article>
    </div>
  )
}
