import { describe, expect, it } from "vitest"

import {
  approvalDefaults,
  approvalSchema,
  toApproveBody,
} from "@/features/approvals/approval-schema"
import { makeRequest, makeRequestLine } from "@/test/order-fixtures"

const request = makeRequest({
  status: "SUBMITTED",
  lines: [
    makeRequestLine({ id: "rl-1", quantity: "10.000" }),
    makeRequestLine({ id: "rl-2", product_id: "p-2", quantity: "2.500", unit_of_measure: "KG" }),
  ],
})

function withQuantities(first: string, second: string) {
  const values = approvalDefaults(request)
  values.lines[0].approved_quantity = first
  values.lines[1].approved_quantity = second
  return values
}

describe("approvalSchema", () => {
  it("propone lo pedido y lo envía por línea", () => {
    const values = approvalSchema.parse(approvalDefaults(request))
    expect(toApproveBody(values)).toEqual({
      notes: null,
      lines: [
        { line_id: "rl-1", approved_quantity: "10" },
        { line_id: "rl-2", approved_quantity: "2.5" },
      ],
    })
  })

  it("no admite aprobar más de lo pedido", () => {
    const result = approvalSchema.safeParse(withQuantities("11", "2,5"))
    expect(result.success).toBe(false)
    expect(result.error?.issues[0].path).toEqual(["lines", 0, "approved_quantity"])
    expect(result.error?.issues[0].message).toBe("No puede superar lo pedido (10).")
  })

  it("admite 0 en una línea pero no en todas", () => {
    expect(approvalSchema.safeParse(withQuantities("0", "1")).success).toBe(true)
    const allZero = approvalSchema.safeParse(withQuantities("0", "0"))
    expect(allZero.success).toBe(false)
    expect(allZero.error?.issues[0].message).toMatch(/rechazá la solicitud/)
  })

  it("exige enteros en unidades discretas", () => {
    const result = approvalSchema.safeParse(withQuantities("2.5", "1"))
    expect(result.error?.issues[0].message).toBe("La cantidad debe ser un número entero.")
  })
})
