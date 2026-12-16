import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { makeCustomer } from "@/test/catalog-fixtures"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"

describe("Clientes", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("pide confirmación antes de desactivar un cliente", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([makeCustomer()]),
      "POST /customers/c-1/disable": () => jsonResponse(makeCustomer({ is_active: false })),
    })
    renderRoute("/clientes")

    const openMenu = async () => {
      await user.click(
        await screen.findByRole("button", { name: "Acciones para Distribuidora Norte S.A." })
      )
      await user.click(await screen.findByRole("menuitem", { name: "Desactivar" }))
      return within(await screen.findByRole("alertdialog"))
    }

    let dialog = await openMenu()
    expect(dialog.getByText("¿Desactivar a Distribuidora Norte S.A.?")).toBeInTheDocument()
    await user.click(dialog.getByRole("button", { name: "Cancelar" }))
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull())
    expect(api.calls("POST /customers/c-1/disable")).toHaveLength(0)

    dialog = await openMenu()
    await user.click(dialog.getByRole("button", { name: "Desactivar" }))
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull())
    expect(api.calls("POST /customers/c-1/disable")).toHaveLength(1)
    // La lista se vuelve a consultar tras la mutación.
    await waitFor(() => expect(api.calls("GET /customers").length).toBeGreaterThanOrEqual(2))
  })

  it("mantiene abierta la confirmación y muestra el error si el backend rechaza la acción", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /customers": page([makeCustomer()]),
      "POST /customers/c-1/disable": () =>
        apiError(409, "customer_has_active_operations", "El cliente tiene operaciones en curso."),
    })
    renderRoute("/clientes")
    await user.click(
      await screen.findByRole("button", { name: "Acciones para Distribuidora Norte S.A." })
    )
    await user.click(await screen.findByRole("menuitem", { name: "Desactivar" }))
    const dialog = within(await screen.findByRole("alertdialog"))
    await user.click(dialog.getByRole("button", { name: "Desactivar" }))

    expect(await dialog.findByRole("alert")).toHaveTextContent(
      "El cliente tiene operaciones en curso."
    )
    expect(screen.getByRole("alertdialog")).toBeInTheDocument()
  })

  it("crea un cliente con los campos nuevos y muestra tax_identifier_already_exists en su campo", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([]),
      "POST /customers": () =>
        apiError(409, "tax_identifier_already_exists", "Ya existe un cliente con ese CUIT."),
    })
    renderRoute("/clientes")
    await user.click(await screen.findByRole("button", { name: "Nuevo cliente" }))
    const dialog = within(await screen.findByRole("dialog", { name: "Nuevo cliente" }))

    await user.type(dialog.getByLabelText("Razón social"), "Comercial Sur S.R.L.")
    await user.type(dialog.getByLabelText("Nombre comercial"), "Sur")
    await user.type(dialog.getByLabelText("Identificación fiscal"), "30-22222222-2")
    await user.type(dialog.getByLabelText("Localidad"), "Córdoba")
    await user.type(dialog.getByLabelText("Provincia"), "Córdoba")
    await user.clear(dialog.getByLabelText("País"))
    await user.type(dialog.getByLabelText("País"), "uy")
    await user.click(dialog.getByRole("button", { name: "Crear cliente" }))

    expect(await dialog.findByText("Ya existe un cliente con ese CUIT.")).toBeInTheDocument()
    expect(dialog.getByLabelText("Identificación fiscal")).toHaveAttribute("aria-invalid", "true")
    expect(api.calls("POST /customers")[0].body).toEqual({
      business_name: "Comercial Sur S.R.L.",
      tax_identifier: "30-22222222-2",
      trade_name: "Sur",
      email: null,
      phone: null,
      address: null,
      city: "Córdoba",
      province: "Córdoba",
      country_code: "UY",
      notes: null,
    })
  })

  it("en el detalle muestra la auditoría y edita solo los campos modificados", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers/c-1": makeCustomer(),
      "GET /customers/c-1/contacts": [],
      "PATCH /customers/c-1": () => jsonResponse(makeCustomer({ city: "Funes" })),
    })
    renderRoute("/clientes/c-1")

    expect(
      await screen.findByRole("heading", { name: "Distribuidora Norte S.A." })
    ).toBeInTheDocument()
    const auditCard = screen.getByRole("region", { name: "Auditoría" })
    expect(within(auditCard).getByText("Ana Admin")).toBeInTheDocument()
    expect(within(auditCard).getByText("Sergio Supervisor")).toBeInTheDocument()
    expect(
      await screen.findByText("El cliente no tiene contactos registrados.")
    ).toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Editar" }))
    const dialog = within(await screen.findByRole("dialog", { name: "Editar cliente" }))
    expect(dialog.getByLabelText("Identificación fiscal")).toBeDisabled()
    await user.clear(dialog.getByLabelText("Localidad"))
    await user.type(dialog.getByLabelText("Localidad"), "Funes")
    await user.click(dialog.getByRole("button", { name: "Guardar cambios" }))

    await waitFor(() => expect(api.calls("PATCH /customers/c-1")).toHaveLength(1))
    expect(api.calls("PATCH /customers/c-1")[0].body).toEqual({ city: "Funes" })
  })

  it("oculta alta, edición y contactos editables sin los permisos de escritura", async () => {
    const user = userEvent.setup()
    mockApi({ "GET /customers": page([makeCustomer()]) })
    renderRoute("/clientes", { session: authResponse({ permissions: ["customers.read"] }) })

    await user.click(
      await screen.findByRole("button", { name: "Acciones para Distribuidora Norte S.A." })
    )
    expect(await screen.findByRole("menuitem", { name: "Ver detalle" })).toBeInTheDocument()
    expect(screen.queryByRole("menuitem", { name: "Editar" })).toBeNull()
    expect(screen.queryByRole("menuitem", { name: "Desactivar" })).toBeNull()
    expect(screen.queryByRole("button", { name: "Nuevo cliente" })).toBeNull()
  })
})
