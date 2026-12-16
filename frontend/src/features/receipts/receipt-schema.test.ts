import { describe, expect, it } from "vitest"

import {
  parseSerials,
  receiptLineAliases,
  receiptSchema,
  toReceiptPayload,
  type ReceiptFormInput,
} from "@/features/receipts/receipt-schema"

type Line = ReceiptFormInput["lines"][number]

function line(overrides: Partial<Line> = {}): Line {
  return {
    order_line_id: "ol-1",
    product_id: "p-1",
    product_label: "SKU-001 — Agua",
    tracking_type: "NONE",
    quantity: "",
    damaged_quantity: "",
    lot_code: "",
    manufactured_on: "",
    expires_on: "",
    serial_numbers: "",
    location_id: "",
    notes: "",
    ...overrides,
  }
}

function input(lines: Line[], overrides: Partial<ReceiptFormInput> = {}): ReceiptFormInput {
  return { location_id: "loc-1", received_at: "", notes: "", lines, ...overrides }
}

function errorsOf(result: ReturnType<ReturnType<typeof receiptSchema>["safeParse"]>) {
  if (result.success) return {}
  return Object.fromEntries(
    result.error.issues.map((issue) => [issue.path.join("."), issue.message])
  )
}

describe("receiptSchema", () => {
  it("exige la ubicación de cabecera y al menos una línea con cantidad", () => {
    const errors = errorsOf(receiptSchema().safeParse(input([line()], { location_id: "" })))
    expect(errors.location_id).toBe("Elegí la ubicación de recepción.")
    expect(errors.lines).toBe("Ingresá la cantidad recibida de al menos un producto.")
  })

  it("exige cantidades enteras para unidades discretas y acepta decimales en kilos", () => {
    const products = { "p-1": { unit_of_measure: "UNIT" as const } }
    let errors = errorsOf(receiptSchema(products).safeParse(input([line({ quantity: "1,5" })])))
    expect(errors["lines.0.quantity"]).toBe("La cantidad debe ser un número entero.")

    errors = errorsOf(
      receiptSchema({ "p-1": { unit_of_measure: "KG" } }).safeParse(
        input([line({ quantity: "1,255" })])
      )
    )
    expect(errors).toEqual({})
    errors = errorsOf(
      receiptSchema({ "p-1": { unit_of_measure: "KG" } }).safeParse(
        input([line({ quantity: "1.2555" })])
      )
    )
    expect(errors["lines.0.quantity"]).toMatch(/hasta 3 decimales/)
  })

  it("exige lote (y vencimiento si el producto lo pide) solo en líneas con cantidad", () => {
    const products = { "p-1": { unit_of_measure: "UNIT" as const, requires_expiration: true } }
    const schema = receiptSchema(products)
    // Sin cantidad, la línea no se envía y no se valida el lote.
    expect(
      errorsOf(
        schema.safeParse(
          input([
            line({ tracking_type: "LOT" }),
            line({ order_line_id: "ol-2", product_id: "p-2", quantity: "1" }),
          ])
        )
      )
    ).toEqual({})

    const errors = errorsOf(
      schema.safeParse(input([line({ tracking_type: "LOT", quantity: "3" })]))
    )
    expect(errors["lines.0.lot_code"]).toBe("Ingresá el lote.")
    expect(errors["lines.0.expires_on"]).toBe("El producto exige fecha de vencimiento.")
  })

  it("exige una serie por unidad (buenas + dañadas), sin repetir", () => {
    const schema = receiptSchema({ "p-1": { unit_of_measure: "UNIT" } })
    let errors = errorsOf(
      schema.safeParse(
        input([
          line({
            tracking_type: "SERIAL",
            quantity: "2",
            damaged_quantity: "1",
            serial_numbers: "S1\nS2",
          }),
        ])
      )
    )
    expect(errors["lines.0.serial_numbers"]).toBe("Ingresá una serie por unidad: 3 (cargaste 2).")

    errors = errorsOf(
      schema.safeParse(
        input([line({ tracking_type: "SERIAL", quantity: "2", serial_numbers: "S1\nS1" })])
      )
    )
    expect(errors["lines.0.serial_numbers"]).toBe("La serie S1 está repetida.")

    errors = errorsOf(
      schema.safeParse(
        input([line({ tracking_type: "SERIAL", quantity: "1.5", serial_numbers: "S1" })])
      )
    )
    expect(errors["lines.0.quantity"]).toBe("La cantidad debe ser un número entero.")
  })

  it("valida los productos no esperados: producto elegido, cantidad y que no estén en la orden", () => {
    const errors = errorsOf(
      receiptSchema().safeParse(
        input([
          line({ quantity: "1" }),
          line({ order_line_id: "", product_id: "p-1" }),
          line({ order_line_id: "", product_id: "", quantity: "1" }),
          line({ order_line_id: "", product_id: "p-5", quantity: "0" }),
        ])
      )
    )
    expect(errors["lines.1.product_id"]).toBe("El producto está en la orden: cargalo en su línea.")
    expect(errors["lines.1.quantity"]).toBe("Ingresá la cantidad.")
    expect(errors["lines.3.quantity"]).toBe("Ingresá la cantidad recibida.")
    expect(errors["lines.2.product_id"]).toBe("Elegí el producto.")
  })
})

describe("toReceiptPayload", () => {
  it("envía solo las líneas con cantidad, con lote o series según el seguimiento", () => {
    const parsed = receiptSchema().parse(
      input(
        [
          line({ quantity: "" }),
          line({
            order_line_id: "ol-2",
            product_id: "p-2",
            tracking_type: "LOT",
            quantity: "5",
            damaged_quantity: "1",
            lot_code: " L-1 ",
            expires_on: "2027-01-31",
            location_id: "loc-9",
          }),
          line({
            order_line_id: "",
            product_id: "p-3",
            tracking_type: "SERIAL",
            quantity: "2",
            serial_numbers: " A1 \n\nA2\n",
          }),
        ],
        { notes: "  Remito 55 " }
      )
    )
    const { body, formIndexes } = toReceiptPayload(parsed)
    expect(formIndexes).toEqual([1, 2])
    expect(body).toEqual({
      location_id: "loc-1",
      notes: "Remito 55",
      lines: [
        {
          order_line_id: "ol-2",
          quantity: "5",
          damaged_quantity: "1",
          lot_code: "L-1",
          manufactured_on: null,
          expires_on: "2027-01-31",
          location_id: "loc-9",
        },
        { product_id: "p-3", quantity: "2", damaged_quantity: "0", serial_numbers: ["A1", "A2"] },
      ],
    })
  })

  it("traduce el índice de línea del backend al del formulario", () => {
    const aliases = receiptLineAliases([1, 2])
    expect(aliases["lines.0.lot_code"]).toBe("lines.1.lot_code")
    expect(aliases["lines.1.order_line_id"]).toBe("lines.2.product_id")
  })

  it("separa las series por renglón", () => {
    expect(parseSerials(" a \r\nb\n\n c")).toEqual(["a", "b", "c"])
  })
})
