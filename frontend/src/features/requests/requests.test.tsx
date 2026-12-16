import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { makeCustomer, makeProduct } from "@/test/catalog-fixtures"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import { makeApproval, makeAvailability, makeRequest } from "@/test/order-fixtures"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"

const WAREHOUSE_OPTION = { id: "w-1", code: "DEP1", name: "Depósito Central", city: "Rosario" }

const CUSTOMER_PERMISSIONS = [
  "customers.read",
  "products.read",
  "inventory.read",
  "orders.create",
  "requests.read",
  "orders.read",
  "shipments.read",
  "reports.read",
]

function customerUser(permissions = CUSTOMER_PERMISSIONS) {
  return authResponse({
    id: "u-9",
    full_name: "Carla Cliente",
    user_type: "external",
    customer: { id: "c-1", business_name: "Distribuidora Norte S.A." },
    roles: [{ id: 10, name: "CUSTOMER_USER", customer_id: "c-1" }],
    permissions,
  })
}

describe("Solicitudes", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("crea un despacho consultando la disponibilidad en vivo de cada línea", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([makeCustomer()]),
      "GET /requests/warehouse-options": [WAREHOUSE_OPTION],
      "GET /products": page([makeProduct()]),
      "GET /availability": {
        items: [
          makeAvailability({
            available_quantity: "5.000",
            excluded_outbound_blocked: "2.000",
            excluded_expired: "1.000",
          }),
        ],
      },
      "POST /requests": () => jsonResponse(makeRequest(), 201),
      "GET /requests/r-1": makeRequest(),
    })
    renderRoute("/solicitudes/nueva")
    const form = within(await screen.findByRole("form", { name: "Solicitud" }))

    const customer = form.getByLabelText("Cliente")
    await waitFor(() => expect(within(customer).getAllByRole("option")).toHaveLength(2))
    await user.selectOptions(customer, "c-1")
    await user.selectOptions(form.getByLabelText("Tipo de solicitud"), "DISPATCH")
    const warehouse = form.getByLabelText("Depósito")
    await waitFor(() => expect(within(warehouse).getAllByRole("option")).toHaveLength(2))
    await user.selectOptions(warehouse, "w-1")

    const line = within(screen.getByRole("group", { name: "Línea 1" }))
    expect(line.getByText(/Elegí el depósito y el producto/)).toBeInTheDocument()
    const picker = line.getByLabelText("Producto")
    await waitFor(() => expect(within(picker).getAllByRole("option")).toHaveLength(2))
    await user.selectOptions(picker, "p-1")

    const availability = within(await line.findByRole("group", { name: "Disponibilidad" }))
    expect(availability.getByText("5")).toBeInTheDocument()
    expect(
      availability.getByText("No disponible: 2 en ubicaciones bloqueadas para salida · 1 vencido.")
    ).toBeInTheDocument()
    const query = new URLSearchParams(api.calls("GET /availability").at(-1)!.search)
    expect(query.get("customer_id")).toBe("c-1")
    expect(query.get("warehouse_id")).toBe("w-1")
    expect(query.get("product_ids")).toBe("p-1")

    await user.type(line.getByLabelText("Cantidad"), "8")
    expect(await availability.findByText(/Supera lo disponible/)).toBeInTheDocument()

    // DISPATCH exige destino.
    await user.click(form.getByRole("button", { name: "Guardar borrador" }))
    expect(await form.findByText("Ingresá el destinatario.")).toBeInTheDocument()
    expect(form.getByText("Ingresá la dirección de entrega.")).toBeInTheDocument()
    expect(api.calls("POST /requests")).toHaveLength(0)

    await user.type(form.getByLabelText("Destinatario"), "Kiosco Centro")
    await user.type(form.getByLabelText("Dirección"), "San Martín 100")
    await user.click(form.getByRole("button", { name: "Guardar borrador" }))

    await waitFor(() => expect(api.calls("POST /requests")).toHaveLength(1))
    expect(api.calls("POST /requests")[0].body).toEqual({
      customer_id: "c-1",
      request_type: "DISPATCH",
      warehouse_id: "w-1",
      priority: "NORMAL",
      required_date: null,
      destination: {
        recipient_name: "Kiosco Centro",
        address: "San Martín 100",
        city: null,
        province: null,
        postal_code: null,
        country_code: "AR",
        phone: null,
        email: null,
      },
      supplier_name: null,
      notes: null,
      lines: [{ product_id: "p-1", lot_id: null, quantity: "8", notes: null }],
    })
    expect(await screen.findByRole("heading", { name: "SOL-000001" })).toBeInTheDocument()
  })

  it("el usuario de cliente crea con su cliente forzado y los depósitos de la API de solicitudes", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /requests/warehouse-options": [WAREHOUSE_OPTION],
      "GET /products": page([makeProduct()]),
      "POST /requests": () =>
        jsonResponse(makeRequest({ request_type: "INBOUND", destination: null }), 201),
      "GET /requests/r-1": makeRequest({ request_type: "INBOUND", destination: null }),
    })
    renderRoute("/solicitudes/nueva", { session: customerUser() })
    const form = within(await screen.findByRole("form", { name: "Solicitud" }))

    expect(form.queryByRole("combobox", { name: "Cliente" })).not.toBeInTheDocument()
    expect(form.getByText("Distribuidora Norte S.A.")).toBeInTheDocument()
    expect(api.calls("GET /warehouses")).toHaveLength(0)
    expect(api.calls("GET /inventory/summary")).toHaveLength(0)

    await user.selectOptions(form.getByLabelText("Tipo de solicitud"), "INBOUND")
    const warehouse = form.getByLabelText("Depósito")
    await waitFor(() => expect(within(warehouse).getAllByRole("option")).toHaveLength(2))
    expect(
      within(warehouse).getByRole("option", { name: "DEP1 — Depósito Central (Rosario)" })
    ).toBeInTheDocument()
    expect(api.calls("GET /requests/warehouse-options")).not.toHaveLength(0)
    await user.selectOptions(warehouse, "w-1")
    await user.type(form.getByLabelText("Proveedor"), "Proveedor Uno")
    const line = within(screen.getByRole("group", { name: "Línea 1" }))
    const picker = line.getByLabelText("Producto")
    await waitFor(() => expect(within(picker).getAllByRole("option")).toHaveLength(2))
    await user.selectOptions(picker, "p-1")
    await user.type(line.getByLabelText("Cantidad"), "4")
    // INBOUND no consulta disponibilidad ni pide destino.
    expect(line.queryByRole("group", { name: "Disponibilidad" })).not.toBeInTheDocument()
    expect(form.queryByLabelText("Destinatario")).not.toBeInTheDocument()

    await user.click(form.getByRole("button", { name: "Guardar borrador" }))
    await waitFor(() => expect(api.calls("POST /requests")).toHaveLength(1))
    const body = api.calls("POST /requests")[0].body as Record<string, unknown>
    expect(body).not.toHaveProperty("customer_id")
    expect(body.supplier_name).toBe("Proveedor Uno")
    expect(body.destination).toBeNull()
    expect(api.calls("GET /availability")).toHaveLength(0)
  })

  it("el listado filtra por depósito (warehouse-options) y 'Mis solicitudes' con true", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /requests": page([makeRequest()]),
      "GET /requests/warehouse-options": [WAREHOUSE_OPTION],
    })
    renderRoute("/solicitudes", { session: customerUser() })
    expect(await screen.findByRole("link", { name: "SOL-000001" })).toBeInTheDocument()
    const warehouse = screen.getByLabelText("Filtrar por depósito")
    await waitFor(() => expect(within(warehouse).getAllByRole("option")).toHaveLength(2))
    await user.selectOptions(warehouse, "w-1")
    await user.click(screen.getByRole("checkbox", { name: "Mis solicitudes" }))
    await waitFor(() => {
      const query = new URLSearchParams(api.calls("GET /requests").at(-1)!.search)
      expect(query.get("warehouse_id")).toBe("w-1")
      expect(query.get("requested_by_me")).toBe("true")
    })
    expect(api.calls("GET /warehouses")).toHaveLength(0)
  })

  it("en borrador permite editar, enviar y cancelar con motivo", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /requests/r-1": makeRequest(),
      "POST /requests/r-1/submit": () => jsonResponse(makeRequest({ status: "SUBMITTED" })),
      "POST /requests/r-1/cancel": () => jsonResponse(makeRequest({ status: "CANCELLED" })),
    })
    renderRoute("/solicitudes/r-1", { session: customerUser() })

    expect(await screen.findByRole("heading", { name: "SOL-000001" })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Editar" })).toHaveAttribute(
      "href",
      "/solicitudes/r-1/editar"
    )
    expect(screen.queryByRole("button", { name: "Retirar" })).not.toBeInTheDocument()
    // Un usuario de cliente nunca ve la decisión.
    expect(screen.queryByRole("link", { name: "Revisar y decidir" })).not.toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Cancelar solicitud" }))
    const dialog = within(await screen.findByRole("dialog"))
    await user.click(dialog.getByRole("button", { name: "Cancelar solicitud" }))
    expect(await dialog.findByText("Ingresá el motivo.")).toBeInTheDocument()
    await user.type(dialog.getByLabelText("Motivo"), "Ya no se necesita")
    await user.click(dialog.getByRole("button", { name: "Cancelar solicitud" }))
    await waitFor(() => expect(api.calls("POST /requests/r-1/cancel")).toHaveLength(1))
    expect(api.calls("POST /requests/r-1/cancel")[0].body).toEqual({ reason: "Ya no se necesita" })

    await user.click(await screen.findByRole("button", { name: "Enviar a aprobación" }))
    const confirm = within(await screen.findByRole("alertdialog"))
    await user.click(confirm.getByRole("button", { name: "Enviar" }))
    await waitFor(() => expect(api.calls("POST /requests/r-1/submit")).toHaveLength(1))
  })

  it("una solicitud enviada se retira con motivo y muestra el historial de aprobaciones", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /requests/r-1": makeRequest({
        status: "SUBMITTED",
        version: 2,
        required_approvals: 2,
        approvals: [
          makeApproval({ id: "ap-old", request_version: 1, counts: false }),
          makeApproval({
            id: "ap-new",
            request_version: 2,
            approver: { id: "u-3", full_name: "Laura Logística" },
            notes: "Ok con stock",
          }),
        ],
      }),
      "POST /requests/r-1/withdraw": () => jsonResponse(makeRequest()),
    })
    renderRoute("/solicitudes/r-1")

    const history = within(await screen.findByRole("table", { name: "Historial de aprobaciones" }))
    expect(history.getByText("v1")).toBeInTheDocument()
    expect(history.getByText("No vigente")).toBeInTheDocument()
    expect(history.getByText("Laura Logística")).toBeInTheDocument()
    expect(history.getByText("Ok con stock")).toBeInTheDocument()
    expect(screen.getByText("1 de 2 requeridas")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Revisar y decidir" })).toHaveAttribute(
      "href",
      "/aprobaciones/r-1"
    )
    expect(screen.queryByRole("link", { name: "Editar" })).not.toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Retirar" }))
    const dialog = within(await screen.findByRole("dialog"))
    await user.type(dialog.getByLabelText("Motivo"), "Falta un producto")
    await user.click(dialog.getByRole("button", { name: "Retirar" }))
    await waitFor(() => expect(api.calls("POST /requests/r-1/withdraw")).toHaveLength(1))
    expect(api.calls("POST /requests/r-1/withdraw")[0].body).toEqual({
      reason: "Falta un producto",
    })
  })

  it("una solicitud convertida enlaza el pedido generado y no admite acciones", async () => {
    mockApi({
      "GET /requests/r-1": makeRequest({
        status: "CONVERTED",
        order_id: "o-1",
        order_number: "PED-000001",
        approvals: [makeApproval({ approver: null, decision: "AUTO_APPROVED" })],
      }),
    })
    renderRoute("/solicitudes/r-1")
    expect(await screen.findByRole("heading", { name: "SOL-000001" })).toBeInTheDocument()
    expect(screen.getAllByRole("link", { name: "PED-000001" })[0]).toHaveAttribute(
      "href",
      "/pedidos/o-1"
    )
    expect(screen.getByText("Sistema")).toBeInTheDocument()
    expect(screen.getByText("Aprobación automática")).toBeInTheDocument()
    for (const name of ["Editar", "Enviar a aprobación", "Retirar", "Cancelar solicitud"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument()
    }
  })

  it("muestra el mensaje propio de request_not_editable", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /requests/r-1": makeRequest(),
      "POST /requests/r-1/submit": () => apiError(409, "request_not_editable"),
    })
    renderRoute("/solicitudes/r-1")
    await user.click(await screen.findByRole("button", { name: "Enviar a aprobación" }))
    const confirm = within(await screen.findByRole("alertdialog"))
    await user.click(confirm.getByRole("button", { name: "Enviar" }))
    expect(
      await confirm.findByText(/solo se modifican las solicitudes en borrador/)
    ).toBeInTheDocument()
  })

  it("sin orders.create solo consulta, y sin requests.read no entra al listado", async () => {
    mockApi({ "GET /requests/r-1": makeRequest() })
    renderRoute("/solicitudes/r-1", {
      session: authResponse({ permissions: ["requests.read"] }),
    })
    expect(await screen.findByRole("heading", { name: "SOL-000001" })).toBeInTheDocument()
    expect(screen.queryByRole("link", { name: "Editar" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Enviar a aprobación" })).not.toBeInTheDocument()
    expect(screen.queryByLabelText("Archivo")).not.toBeInTheDocument()

    const { router } = renderRoute("/solicitudes", {
      session: authResponse({ permissions: ["orders.read"] }),
    })
    await waitFor(() => expect(router.state.location.pathname).toBe("/403"))
  })
})
