import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { makeCustomer, makeIdentifier, makeProduct } from "@/test/catalog-fixtures"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"

const SUPERVISOR_PERMISSIONS = [
  "customers.read",
  "products.read",
  "products.create",
  "products.update",
  "products.disable",
  "categories.manage",
  "identifiers.manage",
  "lots.manage",
]

async function openCreateDialog() {
  const user = userEvent.setup()
  await user.click(await screen.findByRole("button", { name: "Nuevo producto" }))
  const dialog = await screen.findByRole("dialog", { name: "Nuevo producto" })
  return { user, dialog: within(dialog) }
}

describe("Productos", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("muestra en el campo SKU el error sku_already_exists del backend", async () => {
    const api = mockApi({
      "GET /products": page([]),
      "GET /customers": page([makeCustomer()]),
      "GET /categories": page([]),
      "POST /products": () =>
        apiError(409, "sku_already_exists", "Ya existe un producto con ese SKU para el cliente."),
    })
    renderRoute("/productos")
    const { user, dialog } = await openCreateDialog()

    const customerSelect = dialog.getByLabelText("Cliente propietario")
    await waitFor(() =>
      expect(
        within(customerSelect).getByRole("option", { name: /Distribuidora Norte/ })
      ).toBeInTheDocument()
    )
    await user.selectOptions(customerSelect, "c-1")
    await user.type(dialog.getByLabelText("SKU"), "SKU-001")
    await user.type(dialog.getByLabelText("Nombre"), "Agua mineral")
    await user.type(dialog.getByLabelText("Largo (cm)"), "10")
    await user.type(dialog.getByLabelText("Ancho (cm)"), "20")
    await user.type(dialog.getByLabelText("Alto (cm)"), "30,5")

    // Con las tres dimensiones el volumen se calcula (l*w*h/1e6) y no se carga a mano.
    expect(dialog.getByLabelText("Volumen calculado")).toHaveTextContent("0,0061")
    expect(dialog.queryByLabelText("Volumen (m³)")).not.toBeInTheDocument()

    await user.click(dialog.getByRole("button", { name: "Crear producto" }))

    const sku = dialog.getByLabelText("SKU")
    expect(
      await dialog.findByText("Ya existe un producto con ese SKU para el cliente.")
    ).toBeInTheDocument()
    expect(sku).toHaveAttribute("aria-invalid", "true")
    expect(screen.getByRole("dialog", { name: "Nuevo producto" })).toBeInTheDocument()

    const [request] = api.calls("POST /products")
    expect(request.body).toMatchObject({
      customer_id: "c-1",
      sku: "SKU-001",
      name: "Agua mineral",
      unit_of_measure: "UNIT",
      tracking_type: "NONE",
      requires_expiration: false,
      length_cm: "10",
      width_cm: "20",
      height_cm: "30.5",
      weight_kg: null,
      category_id: null,
    })
    expect(request.body).not.toHaveProperty("volume_m3")
  })

  it("asigna a cada campo los errores 422 de details.errors.json", async () => {
    mockApi({
      "GET /products": page([]),
      "GET /customers": page([makeCustomer()]),
      "GET /categories": page([]),
      "POST /products": () =>
        apiError(422, "validation_error", "Los datos enviados no son válidos.", {
          errors: { json: { name: ["El nombre contiene caracteres no permitidos."] } },
        }),
    })
    renderRoute("/productos")
    const { user, dialog } = await openCreateDialog()
    const customerSelect = dialog.getByLabelText("Cliente propietario")
    await waitFor(() => expect(within(customerSelect).getAllByRole("option")).toHaveLength(2))
    await user.selectOptions(customerSelect, "c-1")
    await user.type(dialog.getByLabelText("SKU"), "X1")
    await user.type(dialog.getByLabelText("Nombre"), "Nombre<>")
    await user.click(dialog.getByRole("button", { name: "Crear producto" }))

    expect(
      await dialog.findByText("El nombre contiene caracteres no permitidos.")
    ).toBeInTheDocument()
    expect(dialog.getByLabelText("Nombre")).toHaveAttribute("aria-invalid", "true")
  })

  it("valida los campos obligatorios antes de llamar a la API", async () => {
    const api = mockApi({
      "GET /products": page([]),
      "GET /customers": page([makeCustomer()]),
      "GET /categories": page([]),
    })
    renderRoute("/productos")
    const { user, dialog } = await openCreateDialog()
    await user.click(dialog.getByRole("button", { name: "Crear producto" }))

    expect(await dialog.findByText("Elegí el cliente propietario.")).toBeInTheDocument()
    expect(dialog.getByText("Ingresá el SKU.")).toBeInTheDocument()
    expect(dialog.getByText("Ingresá el nombre del producto.")).toBeInTheDocument()
    expect(api.calls("POST /products")).toHaveLength(0)
  })

  it("oculta las acciones de escritura a un usuario de solo lectura", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /products": page([makeProduct()]),
      "GET /categories": page([]),
    })
    renderRoute("/productos", { session: authResponse({ permissions: ["products.read"] }) })

    expect(await screen.findByRole("link", { name: "Agua mineral 500 ml" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Nuevo producto" })).not.toBeInTheDocument()
    // Sin customers.read no se ofrece (ni se consulta) el filtro por cliente.
    expect(screen.queryByLabelText("Filtrar por cliente")).not.toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Acciones para SKU-001" }))
    expect(await screen.findByRole("menuitem", { name: "Ver detalle" })).toBeInTheDocument()
    expect(screen.queryByRole("menuitem", { name: "Editar" })).not.toBeInTheDocument()
    expect(screen.queryByRole("menuitem", { name: "Desactivar" })).not.toBeInTheDocument()
  })

  it("solo muestra la transferencia de propietario con products.transfer_owner", async () => {
    mockApi({
      "GET /products/p-1": makeProduct(),
      "GET /products/p-1/identifiers": [],
    })
    const { unmount } = renderRoute("/productos/p-1", {
      session: authResponse({ permissions: SUPERVISOR_PERMISSIONS }),
    })
    expect(await screen.findByRole("heading", { name: "Agua mineral 500 ml" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Editar" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Transferir propietario" })).not.toBeInTheDocument()
    unmount()

    renderRoute("/productos/p-1")
    expect(
      await screen.findByRole("button", { name: "Transferir propietario" })
    ).toBeInTheDocument()
  })

  it("transfiere el propietario con motivo obligatorio y confirmación", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /products/p-1": makeProduct(),
      "GET /products/p-1/identifiers": [],
      "GET /customers": page([
        makeCustomer(),
        makeCustomer({ id: "c-2", business_name: "Comercial Sur S.R.L." }),
      ]),
      "GET /categories": page([]),
      "POST /products/p-1/transfer-owner": () =>
        jsonResponse(makeProduct({ customer_id: "c-2", customer_name: "Comercial Sur S.R.L." })),
    })
    renderRoute("/productos/p-1")
    await user.click(await screen.findByRole("button", { name: "Transferir propietario" }))
    const dialog = within(await screen.findByRole("dialog", { name: "Transferir propietario" }))

    const target = dialog.getByLabelText("Cliente destino")
    await waitFor(() =>
      expect(
        within(target).getByRole("option", { name: "Comercial Sur S.R.L." })
      ).toBeInTheDocument()
    )
    // El propietario actual no se ofrece como destino.
    expect(within(target).queryByRole("option", { name: /Distribuidora Norte/ })).toBeNull()
    await user.selectOptions(target, "c-2")
    await user.type(dialog.getByLabelText("Motivo"), "corto")
    await user.click(dialog.getByRole("button", { name: "Continuar" }))
    expect(
      await dialog.findByText("El motivo debe tener al menos 10 caracteres.")
    ).toBeInTheDocument()

    await user.type(dialog.getByLabelText("Motivo"), " — cambio de titularidad acordado")
    await user.click(dialog.getByRole("button", { name: "Continuar" }))
    expect(await dialog.findByText("Confirmá la transferencia")).toBeInTheDocument()
    expect(api.calls("POST /products/p-1/transfer-owner")).toHaveLength(0)

    await user.click(dialog.getByRole("button", { name: "Confirmar transferencia" }))
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "Transferir propietario" })).toBeNull()
    )
    const [request] = api.calls("POST /products/p-1/transfer-owner")
    expect(request.body).toEqual({
      target_customer_id: "c-2",
      reason: "corto — cambio de titularidad acordado",
      category_id: null,
    })
  })

  it("muestra el QR como SVG y valida el dígito verificador antes de enviar", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /products/p-1": makeProduct({ identifiers_count: 2 }),
      "GET /products/p-1/identifiers": [
        makeIdentifier(),
        makeIdentifier({
          id: "i-2",
          identifier_type: "QR",
          barcode_format: null,
          value: "TRC-ABCDEFGHJKMNPQRS",
          is_primary: false,
        }),
      ],
      "POST /products/p-1/identifiers": (request) =>
        jsonResponse(makeIdentifier({ id: "i-3", ...(request.body as object) }), 201),
    })
    renderRoute("/productos/p-1")

    const qr = await screen.findByRole("img", { name: "Código QR TRC-ABCDEFGHJKMNPQRS" })
    expect(qr.tagName.toLowerCase()).toBe("svg")

    await user.click(screen.getByRole("button", { name: "Nuevo identificador" }))
    const dialog = within(await screen.findByRole("dialog", { name: "Nuevo identificador" }))
    await user.type(dialog.getByLabelText("Código de barras"), "7790001000014")
    await user.click(dialog.getByRole("button", { name: "Agregar identificador" }))
    expect(await dialog.findByText("El dígito verificador no es válido.")).toBeInTheDocument()
    expect(api.calls("POST /products/p-1/identifiers")).toHaveLength(0)

    // QR: el valor lo genera siempre el backend, el formulario no lo envía.
    await user.selectOptions(dialog.getByLabelText("Tipo"), "QR")
    expect(dialog.queryByLabelText("Código de barras")).toBeNull()
    await user.click(dialog.getByRole("button", { name: "Agregar identificador" }))
    await waitFor(() => expect(api.calls("POST /products/p-1/identifiers")).toHaveLength(1))
    expect(api.calls("POST /products/p-1/identifiers")[0].body).toEqual({
      identifier_type: "QR",
      is_primary: false,
      notes: null,
    })
  })
})
