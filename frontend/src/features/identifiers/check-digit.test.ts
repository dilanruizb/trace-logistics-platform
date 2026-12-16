import { describe, expect, it } from "vitest"

import { barcodeError, hasValidGs1CheckDigit } from "@/features/identifiers/check-digit"
import { normalizeScan } from "@/features/identifiers/normalize-scan"

describe("dígito verificador GS1", () => {
  it.each([
    ["7790001000019", true],
    ["7790001000014", false],
    ["96385074", true], // EAN-8
    ["036000291452", true], // UPC-A
    ["10012345678902", true], // GTIN-14
  ])("%s → %s", (code, valid) => {
    expect(hasValidGs1CheckDigit(code)).toBe(valid)
  })

  it("valida longitud por formato y no restringe Code 128", () => {
    expect(barcodeError("EAN_13", "123")).toMatch(/13 dígitos/)
    expect(barcodeError("EAN_8", "96385074")).toBeNull()
    expect(barcodeError("CODE_128", "ABC-123")).toBeNull()
  })

  it("normaliza el texto de un escaneo", () => {
    expect(normalizeScan("  ABC\u0000123\r\n")).toBe("ABC123")
  })
})
