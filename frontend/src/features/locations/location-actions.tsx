import { Lock, LockOpen, MoreHorizontal, Pencil, Plus, Power, PowerOff } from "lucide-react"

import type { ConfirmRequest } from "@/components/confirm-dialog"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { canHaveChildren } from "@/features/locations/location-schema"
import {
  isBlockedFor,
  locationBlockActionLabel,
  locationBlockRequest,
  locationStatusRequest,
} from "@/features/locations/location-status"
import { useSetLocationActive, useSetLocationBlocked } from "@/features/locations/use-locations"
import type { Location, LocationBlockDirection } from "@/types/locations"

const BLOCK_DIRECTIONS: readonly LocationBlockDirection[] = ["inbound", "outbound"]

interface LocationActionsProps {
  location: Location
  onEdit: (location: Location) => void
  onConfirm: (request: ConfirmRequest) => void
  /** Si se indica, ofrece crear una ubicación hija. */
  onAddChild?: (location: Location) => void
}

/** Menú de acciones de administración de una ubicación (requiere `warehouses.manage`). */
export function LocationActions({ location, onEdit, onConfirm, onAddChild }: LocationActionsProps) {
  const setActive = useSetLocationActive()
  const setBlocked = useSetLocationBlocked()
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon-sm" aria-label={`Acciones para ${location.full_code}`}>
          <MoreHorizontal aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {onAddChild && canHaveChildren(location.location_type) && location.is_active && (
          <DropdownMenuItem onSelect={() => onAddChild(location)}>
            <Plus aria-hidden="true" />
            Agregar ubicación hija
          </DropdownMenuItem>
        )}
        <DropdownMenuItem onSelect={() => onEdit(location)}>
          <Pencil aria-hidden="true" />
          Editar
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        {BLOCK_DIRECTIONS.map((direction) => (
          <DropdownMenuItem
            key={direction}
            onSelect={() =>
              onConfirm(locationBlockRequest(location, direction, setBlocked.mutateAsync))
            }
          >
            {isBlockedFor(location, direction) ? (
              <LockOpen aria-hidden="true" />
            ) : (
              <Lock aria-hidden="true" />
            )}
            {locationBlockActionLabel(location, direction)}
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem
          variant={location.is_active ? "destructive" : "default"}
          onSelect={() => onConfirm(locationStatusRequest(location, setActive.mutateAsync))}
        >
          {location.is_active ? <PowerOff aria-hidden="true" /> : <Power aria-hidden="true" />}
          {location.is_active ? "Desactivar" : "Reactivar"}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
