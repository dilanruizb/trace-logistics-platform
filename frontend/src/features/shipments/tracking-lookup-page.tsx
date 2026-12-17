import { PackageSearch } from "lucide-react"
import { Link, useParams } from "react-router"

import { EmptyState, QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { PageHeader } from "@/components/page-header"
import { ShipmentStatusBadge } from "@/components/shipment-badges"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { DeliveryHistorySection } from "@/features/deliveries/delivery-history-section"
import { DELIVERY_HISTORY_STATUSES } from "@/features/deliveries/delivery-rules"
import { useAuth } from "@/features/auth/auth-context"
import { destinationAddress } from "@/features/requests/request-format"
import { safeTrackingUrl } from "@/features/shipments/shipment-rules"
import { TrackingSearchForm } from "@/features/shipments/tracking-search-form"
import { TrackingTimeline } from "@/features/shipments/tracking-timeline"
import { useShipmentByTracking } from "@/features/shipments/use-shipments"
import { isApiError } from "@/services/api-client"

/** Búsqueda de un envío por código de seguimiento (`/seguimiento` y `/seguimiento/:code`). */
export function TrackingLookupPage() {
  const { code = "" } = useParams()
  const { data, error, isPending, isError, isFetching, refetch } = useShipmentByTracking(code)
  const externalUrl = safeTrackingUrl(data?.tracking_url)
  const { hasPermission } = useAuth()

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Seguimiento"
        description="Consultá el estado de un envío con su código de seguimiento."
        actions={<TrackingSearchForm key={code} initial={code} />}
      />
      {code === "" ? (
        <EmptyState icon={PackageSearch} title="Ingresá un código de seguimiento para buscar." />
      ) : isPending ? (
        <div className="flex flex-col gap-3">
          <span role="status" className="sr-only">
            Buscando envío…
          </span>
          <Skeleton className="h-8 w-64" />
          <Skeleton className="h-32 w-full" />
        </div>
      ) : isError ? (
        isApiError(error) && error.status === 404 ? (
          <EmptyState
            icon={PackageSearch}
            title="No encontramos un envío con ese código."
            description="Revisá el código o confirmá que el envío te corresponde."
          />
        ) : (
          <QueryError
            title="No se pudo buscar el envío."
            error={error}
            onRetry={() => void refetch()}
            retrying={isFetching}
          />
        )
      ) : (
        <>
          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="flex flex-wrap items-center gap-3 text-base">
                <Link to={`/envios/${data.id}`} className="font-mono hover:underline">
                  {data.number}
                </Link>
                <ShipmentStatusBadge status={data.status} />
              </CardTitle>
            </CardHeader>
            <CardContent>
              <DetailList
                items={[
                  {
                    label: "Código de seguimiento",
                    value: <span className="font-mono">{data.tracking_code}</span>,
                  },
                  { label: "Transportista", value: data.carrier_name },
                  { label: "Destinatario", value: data.destination?.recipient_name },
                  { label: "Dirección", value: destinationAddress(data.destination) },
                  {
                    label: "Enlace del transportista",
                    value: externalUrl ? (
                      <a
                        href={externalUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="hover:underline"
                      >
                        Ver en el transportista
                      </a>
                    ) : null,
                  },
                ]}
              />
            </CardContent>
          </Card>
          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="text-base">Seguimiento</CardTitle>
            </CardHeader>
            <CardContent>
              <TrackingTimeline shipmentId={data.id} />
            </CardContent>
          </Card>
          {DELIVERY_HISTORY_STATUSES.includes(data.status) && hasPermission("deliveries.read") && (
            <Card className="gap-4">
              <CardHeader>
                <CardTitle className="text-base">Entregas</CardTitle>
              </CardHeader>
              <CardContent>
                <DeliveryHistorySection shipmentId={data.id} showLink={false} />
              </CardContent>
            </Card>
          )}
        </>
      )}
    </div>
  )
}
