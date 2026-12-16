import { describe, expect, it } from "vitest"

import { excludedSummary } from "@/features/requests/request-format"
import { makeAvailability } from "@/test/order-fixtures"

describe("excludedSummary", () => {
  it("incluye lo que ya está en ubicaciones de despacho", () => {
    expect(
      excludedSummary(
        makeAvailability({ excluded_expired: "1.000", excluded_dispatch_staging: "3.000" })
      )
    ).toBe("No disponible: 1 vencido · 3 en ubicaciones de despacho.")
  })

  it("solo lo de despacho", () => {
    expect(excludedSummary(makeAvailability({ excluded_dispatch_staging: "2.500" }))).toBe(
      "No disponible: 2,5 en ubicaciones de despacho."
    )
  })

  it("sin exclusiones no muestra nada", () => {
    expect(excludedSummary(makeAvailability())).toBeNull()
  })
})
