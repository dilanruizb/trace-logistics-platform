import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { makeIdentifier, makeLot } from "@/test/catalog-fixtures"
import { mockApi, page, type CapturedRequest } from "@/test/fetch-mock"
import { jsonResponse, renderRoute } from "@/test/render"
import type { LookupResponse } from "@/types/identifiers"

const product = {
  id: "p-1",
  sku: "SKU-001",
  name: "Agua mineral 500 ml",
  customer_id: "c-1",
  customer_name: "Distribuidora Norte S.A.",
  is_active: true,
  tracking_type: "LOT" as const,
}

function lookupHandler(request: CapturedRequest) {
  const code = new URLSearchParams(request.search).get("code") ?? ""
  const body: LookupResponse =
    code === "7790001000019"
      ? {
          code,
          matches: [
            {
              match_type: "identifier",
              product,
              identifier: makeIdentifier(),
              lot: null,
              serial: null,
            },
          ],
        }
      : code === "L-2026-01"
        ? {
            code,
            matches: [
              { match_type: "lot", product, identifier: null, lot: makeLot(), serial: null },
            ],
          }
        : { code, matches: [] }
  return jsonResponse(body)
}

describe("Buscar por código (lector de códigos)", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("busca al presionar Enter, muestra las coincidencias y queda listo para el siguiente escaneo", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([]),
      "GET /identifiers/lookup": lookupHandler,
    })
    renderRoute("/identificadores")

    const input = await screen.findByLabelText("Código a buscar")
    expect(input).toHaveFocus()

    // Un lector "tipea" el código y envía Enter (a veces con espacios o caracteres de control).
    await user.type(input, " 7790001000019\t{Enter}")

    expect(await screen.findByRole("link", { name: "Agua mineral 500 ml" })).toHaveAttribute(
      "href",
      "/productos/p-1"
    )
    expect(screen.getByText("Identificador")).toBeInTheDocument()
    expect(input).toHaveValue("")
    expect(input).toHaveFocus()
    const [first] = api.calls("GET /identifiers/lookup")
    expect(new URLSearchParams(first.search).get("code")).toBe("7790001000019")

    // Escanear un lote: nueva búsqueda sin tocar el mouse.
    await user.type(input, "L-2026-01{Enter}")
    const table = await screen.findByRole("table", { name: "Coincidencias" })
    expect(await within(table).findByText("L-2026-01")).toBeInTheDocument()
    expect(within(table).getByText("Lote")).toBeInTheDocument()
    expect(input).toHaveFocus()

    // El mismo código escaneado de nuevo vuelve a consultar (cada escaneo es un evento).
    await user.type(input, "L-2026-01{Enter}")
    await waitFor(() => expect(api.calls("GET /identifiers/lookup")).toHaveLength(3))
  })

  it("informa cuando el código no tiene coincidencias e ignora un Enter vacío", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([]),
      "GET /identifiers/lookup": lookupHandler,
    })
    renderRoute("/identificadores")
    const input = await screen.findByLabelText("Código a buscar")

    await user.type(input, "{Enter}")
    expect(api.calls("GET /identifiers/lookup")).toHaveLength(0)

    await user.type(input, "NO-EXISTE{Enter}")
    expect(await screen.findByText('Sin coincidencias para "NO-EXISTE".')).toBeInTheDocument()
  })
})
