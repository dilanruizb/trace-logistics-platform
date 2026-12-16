import { z } from "zod"

import { normalizeQuantity, quantityError } from "@/lib/quantity"
import { optionalText } from "@/lib/zod-helpers"
import type { TransferCreate } from "@/types/transfers"

const lineSchema = z.object({
  balance_id: z.string(),
  product_id: z.string(),
  lot_id: z.string().nullable(),
  serial_id: z.string().nullable(),
  from_location_id: z.string(),
  /** Para mostrar y validar (no se envían). */
  label: z.string(),
  max: z.string(),
  integer: z.boolean(),
  quantity: z.string().transform(normalizeQuantity),
})

export function transferSchema(requireCustomer: boolean) {
  return z
    .object({
      customer_id: z.string(),
      from_warehouse_id: z.string().min(1, "Elegí el depósito de origen."),
      to_warehouse_id: z.string().min(1, "Elegí el depósito de destino."),
      to_location_id: z.string().min(1, "Elegí la ubicación de destino."),
      notes: optionalText(1000),
      lines: z.array(lineSchema).min(1, "Agregá al menos un saldo a transferir."),
    })
    .superRefine((values, ctx) => {
      if (requireCustomer && values.customer_id === "") {
        ctx.addIssue({ code: "custom", path: ["customer_id"], message: "Elegí el cliente." })
      }
      if (values.to_warehouse_id !== "" && values.to_warehouse_id === values.from_warehouse_id) {
        ctx.addIssue({
          code: "custom",
          path: ["to_warehouse_id"],
          message: "El destino debe ser otro depósito. Dentro del mismo, cambiá la ubicación.",
        })
      }
      values.lines.forEach((line, index) => {
        const problem = quantityError(line.quantity, { integer: line.integer, max: line.max })
        if (problem) {
          ctx.addIssue({ code: "custom", path: ["lines", index, "quantity"], message: problem })
        }
      })
    })
}

export type TransferFormInput = z.input<ReturnType<typeof transferSchema>>
export type TransferFormValues = z.output<ReturnType<typeof transferSchema>>

export function toTransferBody(
  values: TransferFormValues,
  includeCustomer: boolean
): TransferCreate {
  return {
    ...(includeCustomer ? { customer_id: values.customer_id } : {}),
    to_location_id: values.to_location_id,
    notes: values.notes,
    lines: values.lines.map((line) => ({
      product_id: line.product_id,
      lot_id: line.lot_id,
      serial_id: line.serial_id,
      from_location_id: line.from_location_id,
      quantity: line.quantity,
    })),
  }
}

export const TRANSFER_FIELDS = [
  "customer_id",
  "from_warehouse_id",
  "to_warehouse_id",
  "to_location_id",
  "notes",
  "lines",
  "lines.*.quantity",
] as const

export const TRANSFER_CODE_FIELDS = {
  location_inbound_blocked: "to_location_id",
  location_outbound_blocked: "lines",
  stock_held_by_discrepancy: "lines",
  location_not_storable: "to_location_id",
  location_customer_mismatch: "to_location_id",
  location_capacity_exceeded: "to_location_id",
  same_warehouse: "to_warehouse_id",
  insufficient_stock: "lines",
} as const
