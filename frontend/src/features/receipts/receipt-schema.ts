import { z } from "zod"

import { normalizeQuantity, quantityError, requiresIntegerQuantity } from "@/lib/quantity"
import { optionalDate, optionalText } from "@/lib/zod-helpers"
import { TRACKING_TYPES, type UnitOfMeasure } from "@/types/products"
import type { ReceiptCreate, ReceiptLineCreate } from "@/types/receipts"

/** Datos del producto que hacen falta para validar una línea (unidad y vencimiento). */
export interface ReceiptProductInfo {
  unit_of_measure?: UnitOfMeasure | null
  requires_expiration?: boolean
}

/** Series tipeadas o escaneadas: una por renglón (se ignoran los vacíos). */
export function parseSerials(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((value) => value.trim())
    .filter((value) => value !== "")
}

const lineSchema = z.object({
  /** Línea de la orden; vacío = producto no esperado. */
  order_line_id: z.string(),
  product_id: z.string(),
  product_label: z.string(),
  tracking_type: z.union([z.enum(TRACKING_TYPES), z.literal("")]),
  quantity: z.string().transform(normalizeQuantity),
  damaged_quantity: z
    .string()
    .transform(normalizeQuantity)
    .transform((value) => (value === "" ? "0" : value)),
  lot_code: z.string().trim().max(64, "Máximo 64 caracteres."),
  manufactured_on: optionalDate(),
  expires_on: optionalDate(),
  serial_numbers: z.string(),
  location_id: z.string(),
  notes: optionalText(500),
})

export type ReceiptLineValues = z.output<typeof lineSchema>

function total(line: Pick<ReceiptLineValues, "quantity" | "damaged_quantity">): number {
  const good = Number(line.quantity || 0)
  const damaged = Number(line.damaged_quantity || 0)
  return (Number.isFinite(good) ? good : 0) + (Number.isFinite(damaged) ? damaged : 0)
}

/** La línea informa mercadería (buena o dañada) y se envía. */
export function hasQuantity(line: Pick<ReceiptLineValues, "quantity" | "damaged_quantity">) {
  return total(line) > 0
}

/**
 * Registro de una recepción. `products` aporta la unidad de medida y si el producto exige
 * vencimiento (por `product_id`). Es una ayuda al usuario: el backend valida todo otra vez.
 */
export function receiptSchema(products: Readonly<Record<string, ReceiptProductInfo>> = {}) {
  return z
    .object({
      location_id: z.string().min(1, "Elegí la ubicación de recepción."),
      received_at: z.string().trim(),
      notes: optionalText(1000),
      lines: z.array(lineSchema),
    })
    .superRefine((values, ctx) => {
      let lineIssues = 0
      const issue = (index: number, field: string, message: string) => {
        lineIssues += 1
        ctx.addIssue({ code: "custom", path: ["lines", index, field], message })
      }
      const expectedProducts = new Set(
        values.lines.filter((line) => line.order_line_id !== "").map((line) => line.product_id)
      )
      const serialOwner = new Map<string, number>()
      let withQuantity = 0

      values.lines.forEach((line, index) => {
        const info = products[line.product_id] ?? {}
        const integer = requiresIntegerQuantity(info.unit_of_measure, line.tracking_type || null)
        const unexpected = line.order_line_id === ""

        if (unexpected && line.product_id === "") issue(index, "product_id", "Elegí el producto.")
        if (unexpected && expectedProducts.has(line.product_id)) {
          issue(index, "product_id", "El producto está en la orden: cargalo en su línea.")
        }

        const goodError =
          line.quantity === "" && !unexpected
            ? null
            : quantityError(line.quantity, { integer, allowZero: true })
        if (goodError) issue(index, "quantity", goodError)
        const damagedError = quantityError(line.damaged_quantity, { integer, allowZero: true })
        if (damagedError) issue(index, "damaged_quantity", damagedError)
        if (goodError || damagedError) return

        if (!hasQuantity(line)) {
          if (unexpected) issue(index, "quantity", "Ingresá la cantidad recibida.")
          return
        }
        withQuantity += 1

        if (line.tracking_type === "LOT") {
          if (line.lot_code === "") issue(index, "lot_code", "Ingresá el lote.")
          if (info.requires_expiration && line.expires_on === null) {
            issue(index, "expires_on", "El producto exige fecha de vencimiento.")
          }
          if (line.manufactured_on && line.expires_on && line.expires_on < line.manufactured_on) {
            issue(
              index,
              "expires_on",
              "El vencimiento no puede ser anterior a la fecha de fabricación."
            )
          }
        }

        if (line.tracking_type === "SERIAL") {
          const serials = parseSerials(line.serial_numbers)
          const units = total(line)
          if (serials.length !== units) {
            issue(
              index,
              "serial_numbers",
              `Ingresá una serie por unidad: ${units.toLocaleString("es-AR")} (cargaste ${serials.length.toLocaleString("es-AR")}).`
            )
            return
          }
          const seen = new Set<string>()
          for (const serial of serials) {
            if (seen.has(serial)) {
              issue(index, "serial_numbers", `La serie ${serial} está repetida.`)
              return
            }
            seen.add(serial)
            const owner = serialOwner.get(serial)
            if (owner !== undefined && owner !== index) {
              issue(index, "serial_numbers", `La serie ${serial} ya está en otra línea.`)
              return
            }
            serialOwner.set(serial, index)
          }
        }
      })

      if (values.lines.length > 0 && withQuantity === 0 && lineIssues === 0) {
        ctx.addIssue({
          code: "custom",
          path: ["lines"],
          message: "Ingresá la cantidad recibida de al menos un producto.",
        })
      }
      if (values.lines.length === 0) {
        ctx.addIssue({
          code: "custom",
          path: ["lines"],
          message: "Agregá al menos un producto.",
        })
      }
    })
}

export type ReceiptFormInput = z.input<ReturnType<typeof receiptSchema>>
export type ReceiptFormValues = z.output<ReturnType<typeof receiptSchema>>

/**
 * Cuerpo de `POST /receipt-orders/{id}/receipts`: solo las líneas con cantidad. Devuelve además
 * el índice de formulario de cada línea enviada, para ubicar los errores del backend.
 */
export function toReceiptPayload(values: ReceiptFormValues): {
  body: ReceiptCreate
  formIndexes: number[]
} {
  const formIndexes: number[] = []
  const lines: ReceiptLineCreate[] = []
  values.lines.forEach((line, index) => {
    if (!hasQuantity(line)) return
    formIndexes.push(index)
    const payload: ReceiptLineCreate =
      line.order_line_id !== ""
        ? { order_line_id: line.order_line_id, quantity: line.quantity || "0" }
        : { product_id: line.product_id, quantity: line.quantity || "0" }
    payload.damaged_quantity = line.damaged_quantity
    if (line.tracking_type === "LOT") {
      payload.lot_code = line.lot_code
      payload.manufactured_on = line.manufactured_on
      payload.expires_on = line.expires_on
    }
    if (line.tracking_type === "SERIAL") payload.serial_numbers = parseSerials(line.serial_numbers)
    if (line.location_id) payload.location_id = line.location_id
    if (line.notes) payload.notes = line.notes
    lines.push(payload)
  })
  const body: ReceiptCreate = { location_id: values.location_id, notes: values.notes, lines }
  if (values.received_at) {
    const date = new Date(values.received_at)
    if (!Number.isNaN(date.getTime())) body.received_at = date.toISOString()
  }
  return { body, formIndexes }
}

const LINE_FIELDS = [
  "product_id",
  "quantity",
  "damaged_quantity",
  "lot_code",
  "manufactured_on",
  "expires_on",
  "serial_numbers",
  "location_id",
  "notes",
] as const

export const RECEIPT_FIELDS = [
  "location_id",
  "received_at",
  "notes",
  "lines",
  ...LINE_FIELDS.map((field) => `lines.*.${field}` as const),
] as const

/** Errores del backend por línea enviada ⇒ línea del formulario (`lines.0.x` ⇒ `lines.3.x`). */
export function receiptLineAliases(formIndexes: readonly number[]): Record<string, string> {
  const aliases: Record<string, string> = {}
  formIndexes.forEach((formIndex, payloadIndex) => {
    for (const field of [...LINE_FIELDS, "order_line_id"]) {
      const target = field === "order_line_id" ? "product_id" : field
      aliases[`lines.${payloadIndex}.${field}`] = `lines.${formIndex}.${target}`
    }
  })
  return aliases
}

export const RECEIPT_CODE_FIELDS = {
  location_inbound_blocked: "location_id",
  location_not_storable: "location_id",
  location_customer_mismatch: "location_id",
  location_capacity_exceeded: "location_id",
  location_warehouse_mismatch: "location_id",
} as const
