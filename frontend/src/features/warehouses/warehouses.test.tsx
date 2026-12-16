import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { makeCustomer } from "@/test/catalog-fixtures"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import { makeLocation, makeWarehouse } from "@/test/inventory-fixtures"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"

const EXTERNAL = {
  user_type: "external" as const,
  customer: { id: "c-1", business_name: "Distribuidora Norte S.A." },
  roles: [{ id: 10, name: "CUSTOMER_USER", customer_id: "c-1" }],
  // Aunque tuviera warehouses.read, un usuario de cliente no ve depósitos ni ubicaciones.
  permissions: ["inventory.read", "receipts.read", "warehouses.read"],
}

describe("Depósitos y ubicaciones", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("un usuario de cliente no ve depósitos en el menú y la ruta responde 403", async () => {
    const api = mockApi()
    renderRoute("/depositos", { session: authResponse(EXTERNAL) })
    expect(await screen.findByRole("heading", { name: "Sin permisos" })).toBeInTheDocument()
    const nav = screen.getAllByRole("navigation", { name: "Navegación principal" })[0]
    expect(within(nav).queryByText("Depósitos")).not.toBeInTheDocument()
    expect(within(nav).queryByText("Ubicaciones")).not.toBeInTheDocument()
    expect(within(nav).getByRole("link", { name: /Inventario/ })).toHaveAttribute(
      "href",
      "/inventario"
    )
    expect(api.calls("GET /warehouses")).toHaveLength(0)
  })

  it("con warehouses.read solo lee: sin alta, edición ni activación", async () => {
    const user = userEvent.setup()
    mockApi({ "GET /warehouses": page([makeWarehouse()]) })
    renderRoute("/depositos", { session: authResponse({ permissions: ["warehouses.read"] }) })

    expect(await screen.findByRole("link", { name: "Depósito Central" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Nuevo depósito" })).not.toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "Acciones para DEP1" }))
    expect(await screen.findByRole("menuitem", { name: "Ver detalle" })).toBeInTheDocument()
    expect(screen.queryByRole("menuitem", { name: "Editar" })).not.toBeInTheDocument()
    expect(screen.queryByRole("menuitem", { name: "Desactivar" })).not.toBeInTheDocument()
  })

  it("crea un depósito con el código en mayúsculas y muestra el 409 en el campo", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /warehouses": page([]),
      "POST /warehouses": () =>
        apiError(409, "warehouse_code_already_exists", "Ya existe un depósito con ese código."),
    })
    renderRoute("/depositos")
    await user.click(await screen.findByRole("button", { name: "Nuevo depósito" }))
    const dialog = within(await screen.findByRole("dialog", { name: "Nuevo depósito" }))
    await user.type(dialog.getByLabelText("Código"), "dep-2")
    await user.type(dialog.getByLabelText("Nombre"), "Depósito Sur")
    await user.click(dialog.getByRole("button", { name: "Crear depósito" }))

    expect(await dialog.findByText("Ya existe un depósito con ese código.")).toBeInTheDocument()
    expect(dialog.getByLabelText("Código")).toHaveAttribute("aria-invalid", "true")
    expect(api.calls("POST /warehouses")[0].body).toEqual({
      code: "DEP-2",
      name: "Depósito Sur",
      address: null,
      city: null,
      province: null,
      country_code: "AR",
      settings: { notes: null },
    })
  })

  it("pide confirmación y muestra warehouse_has_stock al desactivar", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /warehouses": page([makeWarehouse()]),
      "POST /warehouses/w-1/disable": () =>
        apiError(409, "warehouse_has_stock", "El depósito tiene existencia física."),
    })
    renderRoute("/depositos")
    await user.click(await screen.findByRole("button", { name: "Acciones para DEP1" }))
    await user.click(await screen.findByRole("menuitem", { name: "Desactivar" }))
    const dialog = within(await screen.findByRole("alertdialog"))
    await user.click(dialog.getByRole("button", { name: "Desactivar" }))
    expect(await dialog.findByRole("alert")).toHaveTextContent(
      "El depósito tiene existencia física."
    )
  })

  it("muestra el árbol de ubicaciones en el detalle del depósito", async () => {
    mockApi({
      "GET /warehouses/w-1": makeWarehouse(),
      "GET /warehouses/w-1/locations/tree": [
        {
          ...makeLocation({
            id: "z-1",
            location_type: "ZONE",
            special_purpose: null,
            code: "A",
            full_code: "DEP1/A",
            name: "Sector A",
            is_storable: false,
            children_count: 1,
          }),
          children: [
            {
              ...makeLocation({
                id: "p-1",
                parent_id: "z-1",
                location_type: "POSITION",
                special_purpose: null,
                code: "01",
                full_code: "DEP1/A/01",
                name: null,
                inbound_blocked: true,
                outbound_blocked: true,
              }),
              children: [],
            },
          ],
        },
      ],
    })
    renderRoute("/depositos/w-1")
    const tree = await screen.findByRole("tree", { name: "Árbol de ubicaciones" })
    const zone = within(tree).getByRole("treeitem", { name: "DEP1/A" })
    expect(zone).toHaveAttribute("aria-expanded", "true")
    const position = within(zone).getByRole("treeitem", { name: "DEP1/A/01" })
    // Bloqueada en ambos sentidos: se muestran las dos insignias.
    expect(within(position).getByText("Bloqueada para entrada")).toBeInTheDocument()
    expect(within(position).getByText("Bloqueada para salida")).toBeInTheDocument()
    expect(within(position).getByText("Almacenable")).toBeInTheDocument()
    expect(within(zone).getAllByText(/Bloqueada para/)).toHaveLength(2)
  })

  it("exige el propósito especial para una ubicación SPECIAL y filtra padres por jerarquía", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /locations": page([
        makeLocation({
          id: "z-1",
          location_type: "ZONE",
          special_purpose: null,
          code: "A",
          full_code: "DEP1/A",
          name: null,
          is_storable: false,
        }),
        makeLocation({
          id: "a-1",
          location_type: "AISLE",
          special_purpose: null,
          code: "01",
          full_code: "DEP1/A/01",
          name: null,
          is_storable: false,
        }),
      ]),
      "GET /warehouses": page([makeWarehouse()]),
      "GET /customers": page([makeCustomer()]),
      "POST /locations": (request) =>
        jsonResponse(makeLocation({ ...(request.body as object) }), 201),
    })
    renderRoute("/ubicaciones")
    await user.click(await screen.findByRole("button", { name: "Nueva ubicación" }))
    const dialog = within(await screen.findByRole("dialog", { name: "Nueva ubicación" }))

    const warehouse = dialog.getByLabelText("Depósito")
    await waitFor(() => expect(within(warehouse).getAllByRole("option")).toHaveLength(2))
    await user.selectOptions(warehouse, "w-1")
    await user.selectOptions(dialog.getByLabelText("Tipo"), "SPECIAL")
    // Una ubicación especial solo cuelga del depósito o de un sector (ZONE).
    const parent = dialog.getByLabelText("Ubicación padre")
    await waitFor(() =>
      expect(
        within(parent)
          .getAllByRole("option")
          .map((o) => o.textContent)
      ).toEqual(["Ninguna (del depósito)", "DEP1/A (Sector)"])
    )
    await user.type(dialog.getByLabelText("Código"), "insp")
    await user.click(dialog.getByRole("button", { name: "Crear ubicación" }))
    expect(
      await dialog.findByText("Elegí el propósito de la ubicación especial.")
    ).toBeInTheDocument()
    expect(api.calls("POST /locations")).toHaveLength(0)

    await user.selectOptions(dialog.getByLabelText("Propósito especial"), "INSPECTION")
    await user.selectOptions(parent, "z-1")
    await user.type(dialog.getByLabelText("Unidades"), "500")
    await user.click(dialog.getByRole("button", { name: "Crear ubicación" }))
    await waitFor(() => expect(api.calls("POST /locations")).toHaveLength(1))
    expect(api.calls("POST /locations")[0].body).toEqual({
      warehouse_id: "w-1",
      parent_id: "z-1",
      location_type: "SPECIAL",
      special_purpose: "INSPECTION",
      code: "INSP",
      name: null,
      customer_id: null,
      max_units: "500",
      max_weight_kg: null,
      max_volume_m3: null,
    })
  })

  describe("bloqueo de ubicaciones por sentido", () => {
    const ONLY_INBOUND = makeLocation({
      id: "loc-in",
      code: "P1",
      full_code: "DEP1/A/P1",
      name: null,
      location_type: "POSITION",
      special_purpose: null,
      inbound_blocked: true,
    })
    const ONLY_OUTBOUND = makeLocation({
      id: "loc-out",
      code: "P2",
      full_code: "DEP1/A/P2",
      name: null,
      location_type: "POSITION",
      special_purpose: null,
      outbound_blocked: true,
    })

    it("muestra la insignia de cada sentido bloqueado en el listado", async () => {
      mockApi({
        "GET /locations": page([makeLocation(), ONLY_INBOUND, ONLY_OUTBOUND]),
        "GET /warehouses": page([makeWarehouse()]),
      })
      renderRoute("/ubicaciones")
      const table = await screen.findByRole("table", { name: "Ubicaciones" })
      await within(table).findByText("DEP1/A/P2")
      const rows = within(table).getAllByRole("row")
      const rowOf = (code: string) =>
        rows.find((row) => within(row).queryByText(code)) as HTMLElement

      expect(within(rowOf("DEP1/REC")).queryByText(/Bloqueada/)).not.toBeInTheDocument()
      expect(within(rowOf("DEP1/A/P1")).getByText("Bloqueada para entrada")).toBeInTheDocument()
      expect(
        within(rowOf("DEP1/A/P1")).queryByText("Bloqueada para salida")
      ).not.toBeInTheDocument()
      expect(within(rowOf("DEP1/A/P2")).getByText("Bloqueada para salida")).toBeInTheDocument()
      expect(
        within(rowOf("DEP1/A/P2")).queryByText("Bloqueada para entrada")
      ).not.toBeInTheDocument()
    })

    it("ofrece acciones separadas por sentido y envía solo el campo de ese sentido", async () => {
      const user = userEvent.setup()
      const api = mockApi({
        "GET /locations": page([ONLY_INBOUND]),
        "GET /warehouses": page([makeWarehouse()]),
        "PATCH /locations/loc-in": (request) =>
          jsonResponse({ ...ONLY_INBOUND, ...(request.body as object) }),
      })
      renderRoute("/ubicaciones")
      await user.click(await screen.findByRole("button", { name: "Acciones para DEP1/A/P1" }))
      // Bloqueada para entrada: se ofrece desbloquear la entrada y bloquear la salida.
      expect(
        await screen.findByRole("menuitem", { name: "Desbloquear entrada" })
      ).toBeInTheDocument()
      expect(screen.queryByRole("menuitem", { name: "Bloquear entrada" })).not.toBeInTheDocument()
      await user.click(screen.getByRole("menuitem", { name: "Bloquear salida" }))

      // Acción crítica: pide confirmación antes de llamar a la API.
      const dialog = within(await screen.findByRole("alertdialog"))
      expect(dialog.getByText("¿Bloquear DEP1/A/P1 para salida?")).toBeInTheDocument()
      expect(
        dialog.getByText(/no se usará para reservas, egresos ni despachos/)
      ).toBeInTheDocument()
      expect(api.calls("PATCH /locations/loc-in")).toHaveLength(0)
      await user.click(dialog.getByRole("button", { name: "Bloquear salida" }))

      await waitFor(() => expect(api.calls("PATCH /locations/loc-in")).toHaveLength(1))
      expect(api.calls("PATCH /locations/loc-in")[0].body).toEqual({ outbound_blocked: true })
    })

    it("desbloquea la entrada con confirmación y muestra el error del backend", async () => {
      const user = userEvent.setup()
      const api = mockApi({
        "GET /locations": page([ONLY_INBOUND]),
        "GET /warehouses": page([makeWarehouse()]),
        "PATCH /locations/loc-in": () =>
          apiError(403, "internal_user_required", "Solo usuarios internos."),
      })
      renderRoute("/ubicaciones")
      await user.click(await screen.findByRole("button", { name: "Acciones para DEP1/A/P1" }))
      await user.click(await screen.findByRole("menuitem", { name: "Desbloquear entrada" }))
      const dialog = within(await screen.findByRole("alertdialog"))
      await user.click(dialog.getByRole("button", { name: "Desbloquear entrada" }))
      expect(await dialog.findByRole("alert")).toHaveTextContent(
        "Esta acción solo la pueden realizar usuarios internos del operador logístico."
      )
      expect(api.calls("PATCH /locations/loc-in")[0].body).toEqual({ inbound_blocked: false })
    })
  })
})
