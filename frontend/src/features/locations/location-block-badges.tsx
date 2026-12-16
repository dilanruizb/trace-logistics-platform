import { ToneBadge } from "@/components/status-badge"
import type { Location } from "@/types/locations"

/** Insignias del bloqueo por sentido de una ubicación (entrada, salida o ambas). */
export function LocationBlockBadges({
  location,
}: {
  location: Pick<Location, "inbound_blocked" | "outbound_blocked">
}) {
  return (
    <>
      {location.inbound_blocked && <ToneBadge tone="danger">Bloqueada para entrada</ToneBadge>}
      {location.outbound_blocked && <ToneBadge tone="danger">Bloqueada para salida</ToneBadge>}
    </>
  )
}
