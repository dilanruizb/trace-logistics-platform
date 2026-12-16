import { describe, expect, it } from "vitest"

import { pickDefaults, pickSchema, toPickBody } from "@/features/picking/pick-schema"
import { makePickingLine } from "@/test/order-fixtures"

const line = makePickingLine({ quantity_to_pick: "10.000" })

describe("pickSchema", () => {
  it("lo completo no lleva motivo", () => {
    const values = pickSchema(line).parse(pickDefaults(line))
    expect(toPickBody(values, line)).toEqual({ picked_quantity: "10" })
  })

  it("si se recoge menos, el motivo es obligatorio y viaja con las notas", () => {
    const missing = pickSchema(line).safeParse({
      picked_quantity: "7",
      difference_reason: "",
      difference_notes: "",
    })
    expect(missing.error?.issues[0].path).toEqual(["difference_reason"])
    expect(missing.error?.issues[0].message).toBe("Indicá el motivo de la diferencia.")

    const values = pickSchema(line).parse({
      picked_quantity: "7",
      difference_reason: "DAMAGED",
      difference_notes: "Caja rota",
    })
    expect(toPickBody(values, line)).toEqual({
      picked_quantity: "7",
      difference_reason: "DAMAGED",
      difference_notes: "Caja rota",
    })
  })

  it("admite 0 (nada encontrado) pero no más de lo indicado", () => {
    expect(
      pickSchema(line).safeParse({
        picked_quantity: "0",
        difference_reason: "NOT_FOUND",
        difference_notes: "",
      }).success
    ).toBe(true)
    const over = pickSchema(line).safeParse({
      picked_quantity: "11",
      difference_reason: "",
      difference_notes: "",
    })
    expect(over.error?.issues[0].message).toBe("La cantidad no puede superar 10.")
  })

  it("una serie se recoge entera", () => {
    const serial = makePickingLine({ quantity_to_pick: "1.000", serial_id: "s-1" })
    const result = pickSchema(serial).safeParse({
      picked_quantity: "0.5",
      difference_reason: "OTHER",
      difference_notes: "",
    })
    expect(result.error?.issues[0].message).toBe("La cantidad debe ser un número entero.")
  })

  it("las unidades discretas se recogen enteras y las fraccionables admiten decimales", () => {
    const boxes = makePickingLine({ quantity_to_pick: "5.000", unit_of_measure: "BOX" })
    const boxResult = pickSchema(boxes).safeParse({
      picked_quantity: "2.5",
      difference_reason: "OTHER",
      difference_notes: "",
    })
    expect(boxResult.error?.issues[0].message).toBe("La cantidad debe ser un número entero.")

    const kilos = makePickingLine({ quantity_to_pick: "5.000", unit_of_measure: "KG" })
    const kgResult = pickSchema(kilos).safeParse({
      picked_quantity: "2.5",
      difference_reason: "OTHER",
      difference_notes: "",
    })
    expect(kgResult.success).toBe(true)
  })
})
