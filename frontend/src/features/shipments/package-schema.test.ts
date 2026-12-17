import { describe, expect, it } from "vitest"

import {
  packageSchema,
  toPackageBody,
  type PackageFormInput,
} from "@/features/shipments/package-schema"

function input(overrides: Partial<PackageFormInput> = {}): PackageFormInput {
  return {
    package_type: "BOX",
    weight_kg: "5,5",
    length_cm: "",
    width_cm: "",
    height_cm: "",
    label: "",
    items: [
      {
        order_line_id: "ol-1",
        lot_id: "",
        serial_id: "",
        quantity: "4",
        tracking_type: "NONE",
        integer: true,
        packable: 10,
      },
    ],
    ...overrides,
  }
}

function messages(value: PackageFormInput) {
  const result = packageSchema.safeParse(value)
  return result.success ? [] : result.error.issues.map((i) => `${i.path.join(".")}: ${i.message}`)
}

describe("packageSchema", () => {
  it("normaliza el peso con coma y arma el cuerpo del contrato", () => {
    const result = packageSchema.parse(input())
    expect(toPackageBody(result)).toEqual({
      package_type: "BOX",
      weight_kg: "5.5",
      length_cm: null,
      width_cm: null,
      height_cm: null,
      label: null,
      items: [{ order_line_id: "ol-1", lot_id: null, serial_id: null, quantity: "4" }],
    })
  })

  it("exige un peso mayor que 0", () => {
    expect(messages(input({ weight_kg: "" }))).toContain("weight_kg: Ingresá el peso.")
    expect(messages(input({ weight_kg: "0" })).join()).toMatch(/weight_kg.*mayor que 0/)
  })

  it("las dimensiones van juntas", () => {
    expect(messages(input({ length_cm: "40" })).join()).toMatch(/width_cm.*tres dimensiones/)
    expect(messages(input({ length_cm: "40", width_cm: "30", height_cm: "20" }))).toEqual([])
  })

  it("exige al menos un ítem y la línea del pedido", () => {
    expect(messages(input({ items: [] }))).toContain("items: Agregá al menos un ítem.")
    const item = input().items[0]
    expect(messages(input({ items: [{ ...item, order_line_id: "" }] }))).toContain(
      "items.0.order_line_id: Elegí la línea del pedido."
    )
  })

  it("la cantidad no supera lo empacable ni admite decimales en unidades discretas", () => {
    const item = input().items[0]
    expect(messages(input({ items: [{ ...item, quantity: "11" }] })).join()).toMatch(
      /items.0.quantity.*no puede superar 10/
    )
    expect(messages(input({ items: [{ ...item, quantity: "1,5" }] })).join()).toMatch(
      /items.0.quantity.*entero/
    )
  })

  it("lote obligatorio con seguimiento por lote; serie obligatoria y única, cantidad 1", () => {
    const base = input().items[0]
    expect(messages(input({ items: [{ ...base, tracking_type: "LOT" }] }))).toContain(
      "items.0.lot_id: Elegí el lote."
    )
    const serial = { ...base, tracking_type: "SERIAL" as const, quantity: "1" }
    expect(messages(input({ items: [serial] }))).toContain("items.0.serial_id: Elegí la serie.")
    expect(
      messages(input({ items: [{ ...serial, quantity: "2", serial_id: "s-1" }] })).join()
    ).toMatch(/items.0.quantity.*superar 1/)
    expect(
      messages(
        input({
          items: [
            { ...serial, serial_id: "s-1" },
            { ...serial, serial_id: "s-1" },
          ],
        })
      )
    ).toContain("items: No repitas la misma serie en el paquete.")
  })
})
