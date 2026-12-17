import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { apiError, mockApi, page } from "@/test/fetch-mock"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"
import { makeCarrier } from "@/test/shipment-fixtures"

describe("Transportistas", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("la lista filtra por estado, búsqueda y provincia", async () => {
    const user = userEvent.setup()
    const api = mockApi({ "GET /carriers": page([makeCarrier()]) })
    renderRoute("/transportistas?q=sur&estado=activos")
    const table = await screen.findByRole("table", { name: "Transportistas" })
    expect(
      await within(table).findByRole("link", { name: "Transportes del Sur S.A." })
    ).toHaveAttribute("href", "/transportistas/ca-1")
    const first = new URLSearchParams(api.calls("GET /carriers").at(-1)?.search)
    expect(first.get("q")).toBe("sur")
    expect(first.get("is_active")).toBe("true")
    const province = screen.getByLabelText("Filtrar por provincia")
    await user.type(province, "Santa Fe{Enter}")
    await waitFor(() =>
      expect(new URLSearchParams(api.calls("GET /carriers").at(-1)?.search).get("province")).toBe(
        "Santa Fe"
      )
    )
  })

  it("alta: valida el código y la plantilla de URL y muestra carrier_code_already_exists", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /carriers": page([]),
      "POST /carriers": () => apiError(409, "carrier_code_already_exists"),
    })
    renderRoute("/transportistas")
    await user.click(await screen.findByRole("button", { name: "Nuevo transportista" }))
    const form = within(await screen.findByRole("form", { name: "Transportista" }))
    await user.click(form.getByRole("button", { name: "Crear transportista" }))
    expect(await form.findByText("Ingresá el código.")).toBeInTheDocument()
    expect(form.getByText("Ingresá la razón social.")).toBeInTheDocument()

    await user.type(form.getByLabelText(/Código/), "sur")
    await user.type(form.getByLabelText(/Razón social/), "Sur S.A.")
    await user.type(form.getByLabelText("Plantilla de URL de seguimiento"), "https://sur.example/t")
    await user.click(form.getByRole("button", { name: "Crear transportista" }))
    expect(await form.findByText(/Incluí \{tracking\}/)).toBeInTheDocument()

    await user.type(form.getByLabelText("Plantilla de URL de seguimiento"), "?c={{tracking}")
    await user.click(form.getByRole("button", { name: "Crear transportista" }))
    expect(await form.findByText("Ya existe un transportista con ese código.")).toBeInTheDocument()
    expect(api.calls("POST /carriers")[0].body).toMatchObject({
      code: "SUR",
      name: "Sur S.A.",
      integration_type: "MANUAL",
      tracking_url_template: "https://sur.example/t?c={tracking}",
    })
  })

  it("el detalle tiene servicios, contactos, cobertura y usuarios", async () => {
    const user = userEvent.setup()
    mockApi({ "GET /carriers/ca-1": makeCarrier() })
    renderRoute("/transportistas/ca-1")
    expect(
      await screen.findByRole("heading", { name: "Transportes del Sur S.A." })
    ).toBeInTheDocument()
    const services = screen.getByRole("table", { name: "Servicios" })
    expect(within(services).getByText("STD")).toBeInTheDocument()
    await user.click(screen.getByRole("tab", { name: /Contactos/ }))
    expect(screen.getByText("Principal")).toBeInTheDocument()
    await user.click(screen.getByRole("tab", { name: /Usuarios/ }))
    expect(screen.getByText("El transportista tiene 2 usuarios.")).toBeInTheDocument()
  })

  it("desactiva con confirmación y muestra carrier_has_active_shipments", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /carriers/ca-1": makeCarrier(),
      "POST /carriers/ca-1/disable": () => apiError(409, "carrier_has_active_shipments"),
    })
    renderRoute("/transportistas/ca-1")
    await user.click(await screen.findByRole("button", { name: "Desactivar" }))
    const dialog = within(await screen.findByRole("alertdialog"))
    await user.click(dialog.getByRole("button", { name: "Desactivar" }))
    expect(await dialog.findByRole("alert")).toHaveTextContent(
      /envíos despachados, en tránsito o en reparto/
    )
  })

  it("sin carriers.manage el detalle es de solo lectura", async () => {
    const user = userEvent.setup()
    mockApi({ "GET /carriers/ca-1": makeCarrier() })
    renderRoute("/transportistas/ca-1", {
      session: authResponse({ permissions: ["carriers.read"] }),
    })
    await screen.findByRole("heading", { name: "Transportes del Sur S.A." })
    expect(screen.queryByRole("button", { name: "Editar" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Desactivar" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Nuevo servicio" })).not.toBeInTheDocument()
    await user.click(screen.getByRole("tab", { name: /Cobertura/ }))
    expect(screen.queryByRole("button", { name: "Guardar cobertura" })).not.toBeInTheDocument()
    expect(screen.getByRole("list", { name: "Cobertura" })).toBeInTheDocument()
  })

  it("sin carriers.read o para un usuario de cliente no se accede a transportistas", async () => {
    const api = mockApi({ "GET /carriers": page([]) })
    renderRoute("/transportistas", {
      session: authResponse({
        user_type: "external",
        customer: { id: "c-1", business_name: "X" },
        permissions: ["carriers.read", "shipments.read"],
      }),
    })
    expect(await screen.findByText("Error 403")).toBeInTheDocument()
    expect(api.calls("GET /carriers")).toHaveLength(0)
  })

  it("el editor de cobertura reemplaza la lista completa con PUT", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /carriers/ca-1": makeCarrier(),
      "PUT /carriers/ca-1/coverage": () => jsonResponse({}),
    })
    renderRoute("/transportistas/ca-1")
    await user.click(await screen.findByRole("tab", { name: /Cobertura/ }))
    const form = within(await screen.findByRole("form", { name: "Cobertura" }))
    expect(form.getAllByRole("listitem")).toHaveLength(1)

    await user.click(form.getByRole("button", { name: "Agregar regla" }))
    const rule = within(form.getByRole("listitem", { name: "Regla 2" }))
    await user.type(rule.getByLabelText("Provincia"), "Córdoba")
    await user.type(rule.getByLabelText("CP desde"), "5000")
    // Rango incompleto: se rechaza.
    await user.click(form.getByRole("button", { name: "Guardar cobertura" }))
    expect(
      await form.findByText("Completá el rango de códigos postales o dejá ambos vacíos.")
    ).toBeInTheDocument()
    expect(api.calls("PUT /carriers/ca-1/coverage")).toHaveLength(0)

    await user.type(rule.getByLabelText("CP hasta"), "5999")
    await user.click(form.getByRole("button", { name: "Guardar cobertura" }))
    await waitFor(() => expect(api.calls("PUT /carriers/ca-1/coverage")).toHaveLength(1))
    expect(api.calls("PUT /carriers/ca-1/coverage")[0].body).toEqual({
      coverage: [
        {
          country_code: "AR",
          province: "Santa Fe",
          postal_code_from: null,
          postal_code_to: null,
          service_id: null,
        },
        {
          country_code: "AR",
          province: "Córdoba",
          postal_code_from: "5000",
          postal_code_to: "5999",
          service_id: null,
        },
      ],
    })
  })

  it("el verificador de cobertura consulta /covers y muestra el resultado", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /carriers/ca-1": makeCarrier(),
      "GET /carriers/ca-1/covers": (request) =>
        new URLSearchParams(request.search).get("province") === "Santa Fe"
          ? jsonResponse({ covered: true, matches: makeCarrier().coverage })
          : jsonResponse({ covered: false, matches: [] }),
    })
    renderRoute("/transportistas/ca-1")
    await user.click(await screen.findByRole("tab", { name: /Cobertura/ }))
    const checker = within(await screen.findByRole("region", { name: "Verificador de cobertura" }))
    await user.type(checker.getByLabelText("Provincia del destino"), "Santa Fe")
    await user.type(checker.getByLabelText("Código postal del destino"), "2000")
    await user.click(checker.getByRole("button", { name: "Verificar" }))
    expect(await checker.findByText("El destino está cubierto.")).toBeInTheDocument()
    const search = new URLSearchParams(api.calls("GET /carriers/ca-1/covers")[0].search)
    expect(search.get("country_code")).toBe("AR")
    expect(search.get("postal_code")).toBe("2000")

    await user.clear(checker.getByLabelText("Provincia del destino"))
    await user.type(checker.getByLabelText("Provincia del destino"), "Chubut")
    await user.click(checker.getByRole("button", { name: "Verificar" }))
    expect(await checker.findByText("El destino no está cubierto.")).toBeInTheDocument()
  })
})
