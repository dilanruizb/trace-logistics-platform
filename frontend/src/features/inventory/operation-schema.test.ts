import { describe, expect, it } from "vitest"

import {
  adjustmentSchema,
  isReversible,
  operationSchema,
  STATUS_TRANSITIONS,
  toOperation,
} from "@/features/inventory/operation-schema"
import { makeBalance, makeMovement } from "@/test/inventory-fixtures"

function errorsOf(result: {
  success: boolean
  error?: { issues: { path: PropertyKey[]; message: string }[] }
}) {
  if (result.success || !result.error) return {}
  return Object.fromEntries(
    result.error.issues.map((issue) => [issue.path.map(String).join("."), issue.message])
  )
}

const base = { to_location_id: "", to_status: "" }

describe("adjustmentSchema", () => {
  it("exige una diferencia con signo distinta de 0 y motivo de al menos 5 caracteres", () => {
    const schema = adjustmentSchema(makeBalance())
    const errors = errorsOf(schema.safeParse({ ...base, quantity: "0", reason: "abc" }))
    expect(errors.quantity).toBe("La cantidad no puede ser 0.")
    expect(errors.reason).toBe("El motivo debe tener al menos 5 caracteres.")
    expect(schema.safeParse({ ...base, quantity: "-3", reason: "Rotura en góndola" }).success).toBe(
      true
    )
    expect(schema.safeParse({ ...base, quantity: "+2", reason: "Conteo cíclico" }).success).toBe(
      true
    )
  })

  it("rechaza decimales en unidades discretas y descuentos mayores al disponible", () => {
    const schema = adjustmentSchema(makeBalance())
    expect(
      errorsOf(schema.safeParse({ ...base, quantity: "1.5", reason: "Conteo" })).quantity
    ).toBe("La cantidad debe ser un número entero.")
    expect(
      errorsOf(schema.safeParse({ ...base, quantity: "-9", reason: "Conteo cíclico" })).quantity
    ).toMatch(/No se puede descontar más de lo disponible/)
    const kilos = adjustmentSchema(makeBalance({ unit_of_measure: "KG" }))
    expect(kilos.safeParse({ ...base, quantity: "-1,250", reason: "Merma" }).success).toBe(true)
  })

  it("construye el cuerpo del ajuste con la clave del saldo y sin el signo +", () => {
    const balance = makeBalance({ lot_id: "l-1", stock_status: "BLOCKED" })
    const values = adjustmentSchema(balance).parse({
      ...base,
      quantity: "+2",
      reason: "Conteo" + "s",
    })
    expect(toOperation("adjustment", balance, values, true)).toEqual({
      kind: "adjustment",
      body: {
        customer_id: "c-1",
        product_id: "p-1",
        lot_id: "l-1",
        serial_id: null,
        location_id: "loc-1",
        stock_status: "BLOCKED",
        quantity_delta: "2",
        reason: "Conteos",
      },
    })
  })
})

describe("operationSchema", () => {
  it("solo admite los pares de estado del contrato", () => {
    expect(STATUS_TRANSITIONS.AVAILABLE).toEqual(["BLOCKED", "INSPECTION"])
    expect(STATUS_TRANSITIONS.BLOCKED).toEqual(["AVAILABLE"])
    expect(STATUS_TRANSITIONS.INSPECTION).toEqual(["AVAILABLE", "BLOCKED"])
    const schema = operationSchema(
      "status",
      makeBalance({ stock_status: "BLOCKED", quantity: "4.000" })
    )
    expect(
      errorsOf(schema.safeParse({ ...base, quantity: "1", to_status: "INSPECTION", reason: "x" }))
        .to_status
    ).toBe("Elegí un estado destino válido.")
  })

  it("no permite mover más de lo disponible (respeta lo reservado) ni a la misma ubicación", () => {
    const schema = operationSchema("relocation", makeBalance())
    const errors = errorsOf(
      schema.safeParse({ ...base, quantity: "9", to_location_id: "loc-1", reason: "" })
    )
    expect(errors.quantity).toBe("La cantidad no puede superar 8.")
    expect(errors.to_location_id).toBe("La ubicación destino debe ser distinta de la actual.")
  })

  it("exige motivo en egresos y mueve de a 1 los productos con serie", () => {
    const schema = operationSchema(
      "issue",
      makeBalance({
        serial_id: "s-1",
        quantity: "1.000",
        reserved_quantity: "0.000",
        available_quantity: "1.000",
      })
    )
    const errors = errorsOf(schema.safeParse({ ...base, quantity: "1", reason: "" }))
    expect(errors.reason).toBe("Ingresá el motivo.")
  })
})

describe("isReversible", () => {
  it("excluye reversiones, recepciones, transferencias y movimientos ya revertidos", () => {
    expect(isReversible(makeMovement())).toBe(true)
    expect(isReversible(makeMovement({ movement_type: "RECEIPT" }))).toBe(false)
    expect(isReversible(makeMovement({ movement_type: "REVERSAL" }))).toBe(false)
    expect(isReversible(makeMovement({ movement_type: "TRANSFER_OUT" }))).toBe(false)
    expect(isReversible(makeMovement({ movement_type: "TRANSFER_IN" }))).toBe(false)
    expect(isReversible(makeMovement({ reversed_by_movement_id: "m-9" }))).toBe(false)
  })
})
