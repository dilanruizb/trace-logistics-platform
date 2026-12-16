import { z } from "zod"

import { normalizeQuantity, quantityError, requiresIntegerQuantity } from "@/lib/quantity"
import { optionalText } from "@/lib/zod-helpers"
import { TRACKING_TYPES, UNITS_OF_MEASURE } from "@/types/products"
import { ORDER_LINE_REFERENCE, type Reservation } from "@/types/reservations"

export const REFERENCE_TYPE_PATTERN = /^[a-z_]{2,30}$/

export function reservationSchema(requireCustomer: boolean) {
  return z
    .object({
      customer_id: z.string(),
      product_id: z.string().min(1, "Elegí el producto."),
      unit_of_measure: z.union([z.enum(UNITS_OF_MEASURE), z.literal("")]),
      tracking_type: z.union([z.enum(TRACKING_TYPES), z.literal("")]),
      warehouse_id: z.string().min(1, "Elegí el depósito."),
      quantity: z.string().transform(normalizeQuantity),
      lot_id: z.string().transform((value) => (value === "" ? null : value)),
      reference_type: z
        .string()
        .trim()
        .regex(REFERENCE_TYPE_PATTERN, "De 2 a 30 letras minúsculas o guion bajo (p. ej. manual)."),
      reference_id: z
        .string()
        .trim()
        .min(1, "Ingresá la referencia.")
        .max(64, "Máximo 64 caracteres."),
      notes: optionalText(1000),
    })
    .superRefine((values, ctx) => {
      if (requireCustomer && values.customer_id === "") {
        ctx.addIssue({ code: "custom", path: ["customer_id"], message: "Elegí el cliente." })
      }
      const problem = quantityError(values.quantity, {
        integer: requiresIntegerQuantity(
          values.unit_of_measure || null,
          values.tracking_type || null
        ),
      })
      if (problem) ctx.addIssue({ code: "custom", path: ["quantity"], message: problem })
    })
}

export type ReservationFormInput = z.input<ReturnType<typeof reservationSchema>>
export type ReservationFormValues = z.output<ReturnType<typeof reservationSchema>>

export const RESERVATION_FIELDS = [
  "customer_id",
  "product_id",
  "warehouse_id",
  "quantity",
  "lot_id",
  "reference_type",
  "reference_id",
  "notes",
] as const

export const RESERVATION_CODE_FIELDS = {
  insufficient_stock: "quantity",
  location_outbound_blocked: "quantity",
  reservation_already_exists: "reference_id",
  product_inactive: "product_id",
  lot_mismatch: "lot_id",
  customer_scope_violation: "customer_id",
} as const

/** La reserva la gestiona un pedido (se libera o consume desde el pedido, no desde la reserva). */
export function isOrderManaged(reservation: Pick<Reservation, "reference_type">): boolean {
  return reservation.reference_type === ORDER_LINE_REFERENCE
}
