import { z } from "zod"

import { optionalText } from "@/lib/zod-helpers"

/** `datetime-local` válido y no futuro (o vacío). */
function pastDateTime(message: string) {
  return z
    .string()
    .trim()
    .refine(
      (value) => value === "" || !Number.isNaN(new Date(value).getTime()),
      "Fecha y hora inválidas."
    )
    .refine((value) => value === "" || new Date(value).getTime() <= Date.now(), message)
}

export const dispatchSchema = z.object({
  warehouse_id: z.string().min(1, "Elegí el depósito."),
  carrier_id: z.string().min(1, "Elegí el transportista."),
  scheduled_at: z
    .string()
    .trim()
    .refine(
      (value) => value === "" || !Number.isNaN(new Date(value).getTime()),
      "Fecha y hora inválidas."
    ),
  vehicle_plate: optionalText(20),
  driver_name: optionalText(200),
  notes: optionalText(1000),
})
export type DispatchFormInput = z.input<typeof dispatchSchema>
export type DispatchFormValues = z.output<typeof dispatchSchema>

export const DISPATCH_FIELDS = [
  "warehouse_id",
  "carrier_id",
  "scheduled_at",
  "vehicle_plate",
  "driver_name",
  "notes",
] as const

export const confirmDispatchSchema = z.object({
  dispatched_at: pastDateTime("La fecha de despacho no puede ser futura."),
  notes: optionalText(1000),
})
export type ConfirmDispatchInput = z.input<typeof confirmDispatchSchema>
export type ConfirmDispatchValues = z.output<typeof confirmDispatchSchema>

export function toIso(value: string): string | null {
  return value === "" ? null : new Date(value).toISOString()
}
