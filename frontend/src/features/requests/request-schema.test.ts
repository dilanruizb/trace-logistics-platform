import { describe, expect, it } from "vitest"

import {
  emptyLine,
  emptyRequestForm,
  requestSchema,
  toRequestBody,
  type RequestFormInput,
} from "@/features/requests/request-schema"

function form(overrides: Partial<RequestFormInput> = {}): RequestFormInput {
  return {
    ...emptyRequestForm("c-1"),
    warehouse_id: "w-1",
    lines: [
      {
        ...emptyLine(),
        product_id: "p-1",
        product_label: "SKU-001 — Agua",
        unit_of_measure: "UNIT",
        tracking_type: "NONE",
        quantity: "3",
      },
    ],
    ...overrides,
  }
}

function issues(input: RequestFormInput, requireCustomer = true) {
  const result = requestSchema(requireCustomer).safeParse(input)
  if (result.success) return {}
  return Object.fromEntries(
    result.error.issues.map((issue) => [issue.path.join("."), issue.message])
  )
}

describe("requestSchema", () => {
  it("exige tipo, cliente (internos) y depósito", () => {
    const errors = issues({ ...form(), customer_id: "", warehouse_id: "" })
    expect(errors.request_type).toBe("Elegí el tipo de solicitud.")
    expect(errors.customer_id).toBe("Elegí el cliente.")
    expect(errors.warehouse_id).toBe("Elegí el depósito.")
    // El usuario de cliente no elige cliente (el backend lo fuerza).
    expect(issues({ ...form({ request_type: "PICKUP" }), customer_id: "" }, false)).toEqual({})
  })

  it("DISPATCH exige destinatario y dirección", () => {
    const errors = issues(form({ request_type: "DISPATCH" }))
    expect(errors["destination.recipient_name"]).toBe("Ingresá el destinatario.")
    expect(errors["destination.address"]).toBe("Ingresá la dirección de entrega.")

    const ok = form({ request_type: "DISPATCH" })
    ok.destination = { ...ok.destination, recipient_name: "Kiosco", address: "San Martín 100" }
    expect(issues(ok)).toEqual({})
  })

  it("PICKUP admite destino vacío; si se carga algo, pide quién retira", () => {
    expect(issues(form({ request_type: "PICKUP" }))).toEqual({})
    const partial = form({ request_type: "PICKUP" })
    partial.destination = { ...partial.destination, phone: "341 555 0000" }
    expect(issues(partial)["destination.recipient_name"]).toMatch(/quién retira/)
  })

  it("INBOUND exige proveedor y no envía destino", () => {
    expect(issues(form({ request_type: "INBOUND" })).supplier_name).toBe("Ingresá el proveedor.")
    const input = form({ request_type: "INBOUND", supplier_name: "Proveedor Uno" })
    input.destination = { ...input.destination, recipient_name: "No debería viajar" }
    const parsed = requestSchema(true).parse(input)
    const body = toRequestBody(parsed)
    expect(body.destination).toBeNull()
    expect(body.supplier_name).toBe("Proveedor Uno")
  })

  it("DISPATCH no envía proveedor y normaliza el destino", () => {
    const input = form({ request_type: "DISPATCH", supplier_name: "Ignorado" })
    input.destination = {
      ...input.destination,
      recipient_name: " Kiosco ",
      address: "San Martín 100",
      country_code: "ar",
    }
    const body = toRequestBody(requestSchema(true).parse(input))
    expect(body.supplier_name).toBeNull()
    expect(body.destination).toEqual({
      recipient_name: "Kiosco",
      address: "San Martín 100",
      city: null,
      province: null,
      postal_code: null,
      country_code: "AR",
      phone: null,
      email: null,
    })
    expect(body.lines).toEqual([{ product_id: "p-1", lot_id: null, quantity: "3", notes: null }])
  })

  it("exige cantidades enteras en unidades discretas y series; admite decimales en kg", () => {
    const base = form({ request_type: "PICKUP" })
    const decimalUnit = { ...base, lines: [{ ...base.lines[0], quantity: "1,5" }] }
    expect(issues(decimalUnit)["lines.0.quantity"]).toBe("La cantidad debe ser un número entero.")

    const serial = {
      ...base,
      lines: [
        {
          ...base.lines[0],
          unit_of_measure: "KG" as const,
          tracking_type: "SERIAL" as const,
          quantity: "2.5",
        },
      ],
    }
    expect(issues(serial)["lines.0.quantity"]).toBe("La cantidad debe ser un número entero.")

    const kg = {
      ...base,
      lines: [{ ...base.lines[0], unit_of_measure: "KG" as const, quantity: "2,5" }],
    }
    expect(issues(kg)).toEqual({})
    expect(toRequestBody(requestSchema(true).parse(kg)).lines[0].quantity).toBe("2.5")

    const zero = { ...base, lines: [{ ...base.lines[0], quantity: "0" }] }
    expect(issues(zero)["lines.0.quantity"]).toBe("La cantidad debe ser mayor que 0.")
  })

  it("no repite producto + lote, pero admite el mismo producto con otro lote", () => {
    const base = form({ request_type: "PICKUP" })
    const line = { ...base.lines[0], tracking_type: "LOT" as const }
    const repeated = { ...base, lines: [line, { ...line }] }
    expect(issues(repeated)["lines.1.product_id"]).toBe("El producto ya está en otra línea.")
    const otherLot = {
      ...base,
      lines: [
        { ...line, lot_id: "l-1" },
        { ...line, lot_id: "l-2" },
      ],
    }
    expect(issues(otherLot)).toEqual({})
  })
})
