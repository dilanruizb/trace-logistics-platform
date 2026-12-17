import { z } from "zod"

import { destinationHasData, destinationSchema } from "@/features/requests/request-schema"
import { optionalText } from "@/lib/zod-helpers"
import type { Destination } from "@/types/requests"

/** Alta y edición de un envío (transportista, servicio, destino y observaciones). */
export function shipmentSchema(requireDestination: boolean) {
  return z
    .object({
      carrier_id: z.string().min(1, "Elegí el transportista."),
      carrier_service_id: z.string().min(1, "Elegí el servicio."),
      destination: destinationSchema,
      notes: optionalText(1000),
    })
    .superRefine((values, ctx) => {
      const destination = values.destination
      const has = destinationHasData(destination)
      if (requireDestination || has) {
        if (!destination.recipient_name) {
          ctx.addIssue({
            code: "custom",
            path: ["destination", "recipient_name"],
            message: "Ingresá el destinatario.",
          })
        }
        if (requireDestination && !destination.address) {
          ctx.addIssue({
            code: "custom",
            path: ["destination", "address"],
            message: "Ingresá la dirección de entrega.",
          })
        }
      }
    })
}

export type ShipmentFormInput = z.input<ReturnType<typeof shipmentSchema>>
export type ShipmentFormValues = z.output<ReturnType<typeof shipmentSchema>>

export const SHIPMENT_FIELDS = [
  "carrier_id",
  "carrier_service_id",
  "notes",
  "destination.recipient_name",
  "destination.address",
  "destination.city",
  "destination.province",
  "destination.postal_code",
  "destination.country_code",
  "destination.phone",
  "destination.email",
] as const

export const SHIPMENT_CODE_FIELDS = {
  carrier_inactive: "carrier_id",
  carrier_service_inactive: "carrier_service_id",
  destination_not_covered: "carrier_service_id",
} as const

export function destinationToForm(
  destination: Destination | null
): ShipmentFormInput["destination"] {
  return {
    recipient_name: destination?.recipient_name ?? "",
    address: destination?.address ?? "",
    city: destination?.city ?? "",
    province: destination?.province ?? "",
    postal_code: destination?.postal_code ?? "",
    country_code: destination?.country_code ?? "AR",
    phone: destination?.phone ?? "",
    email: destination?.email ?? "",
  }
}

/** Destino a enviar: `null` si no se cargó nada (retiro sin datos). */
export function toDestinationBody(values: ShipmentFormValues): Destination | null {
  const destination = values.destination
  if (!destinationHasData(destination)) return null
  return {
    recipient_name: destination.recipient_name ?? "",
    address: destination.address,
    city: destination.city,
    province: destination.province,
    postal_code: destination.postal_code,
    country_code: destination.country_code ?? "AR",
    phone: destination.phone,
    email: destination.email,
  }
}
