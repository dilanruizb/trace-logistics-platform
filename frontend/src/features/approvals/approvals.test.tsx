import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { apiError, mockApi, page } from "@/test/fetch-mock"
import {
  makeApproval,
  makeApprovalPolicy,
  makeAvailability,
  makeRequest,
  makeRequestLine,
} from "@/test/order-fixtures"
import { authResponse, jsonResponse, renderRoute, testUser } from "@/test/render"

const submitted = makeRequest({
  status: "SUBMITTED",
  lines: [
    makeRequestLine({ id: "rl-1", quantity: "10.000" }),
    makeRequestLine({
      id: "rl-2",
      product_id: "p-2",
      product_sku: "SKU-002",
      product_name: "Gaseosa 2 L",
      quantity: "4.000",
    }),
  ],
})

describe("Aprobaciones", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("la bandeja lista las pendientes y enlaza a la decisión", async () => {
    mockApi({ "GET /approvals/pending": page([submitted]) })
    renderRoute("/aprobaciones")
    const table = within(await screen.findByRole("table", { name: "Aprobaciones pendientes" }))
    expect(await table.findByText("SOL-000001")).toBeInTheDocument()
    expect(table.getByText("0 de 1")).toBeInTheDocument()
    expect(table.getByRole("link", { name: "Revisar SOL-000001" })).toHaveAttribute(
      "href",
      "/aprobaciones/r-1"
    )
  })

  it("aprueba con cantidades editables que no superan lo pedido, mostrando la disponibilidad", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /requests/r-1": submitted,
      "GET /availability": (request) => {
        const product = new URLSearchParams(request.search).get("product_ids")
        return jsonResponse({
          items: [
            makeAvailability({
              product_id: product ?? "p-1",
              available_quantity: product === "p-2" ? "1.000" : "20.000",
            }),
          ],
        })
      },
      "POST /requests/r-1/approve": () =>
        jsonResponse(makeRequest({ status: "CONVERTED", order_id: "o-1" })),
    })
    renderRoute("/aprobaciones/r-1")
    const form = within(await screen.findByRole("form", { name: "Decisión de aprobación" }))
    const lines = within(form.getByRole("table", { name: "Líneas a aprobar" }))
    expect(await lines.findByText("20")).toBeInTheDocument()
    expect(await lines.findByText(/Supera lo disponible/)).toBeInTheDocument()

    const first = form.getByLabelText("Cantidad aprobada de SKU-001")
    expect(first).toHaveValue("10")
    await user.clear(first)
    await user.type(first, "12")
    await user.click(form.getByRole("button", { name: "Aprobar" }))
    expect(await form.findByText("No puede superar lo pedido (10).")).toBeInTheDocument()
    expect(api.calls("POST /requests/r-1/approve")).toHaveLength(0)

    await user.clear(first)
    await user.type(first, "8")
    const second = form.getByLabelText("Cantidad aprobada de SKU-002")
    await user.clear(second)
    await user.type(second, "1")
    await user.type(form.getByLabelText("Notas de la decisión"), "Se aprueba lo disponible")
    await user.click(form.getByRole("button", { name: "Aprobar" }))

    await waitFor(() => expect(api.calls("POST /requests/r-1/approve")).toHaveLength(1))
    expect(api.calls("POST /requests/r-1/approve")[0].body).toEqual({
      notes: "Se aprueba lo disponible",
      lines: [
        { line_id: "rl-1", approved_quantity: "8" },
        { line_id: "rl-2", approved_quantity: "1" },
      ],
    })
  })

  it("rechaza con un motivo de 5 a 500 caracteres", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /requests/r-1": submitted,
      "GET /availability": { items: [makeAvailability()] },
      "POST /requests/r-1/reject": () =>
        jsonResponse(makeRequest({ status: "REJECTED", rejection_reason: "Sin cupo" })),
    })
    renderRoute("/aprobaciones/r-1")
    const form = within(await screen.findByRole("form", { name: "Decisión de aprobación" }))
    await user.click(form.getByRole("button", { name: "Rechazar" }))
    const dialog = within(await screen.findByRole("dialog"))
    await user.type(dialog.getByLabelText("Motivo del rechazo"), "No")
    await user.click(dialog.getByRole("button", { name: "Rechazar" }))
    expect(
      await dialog.findByText("El motivo debe tener al menos 5 caracteres.")
    ).toBeInTheDocument()
    expect(api.calls("POST /requests/r-1/reject")).toHaveLength(0)

    await user.type(dialog.getByLabelText("Motivo del rechazo"), " hay cupo este mes")
    await user.click(dialog.getByRole("button", { name: "Rechazar" }))
    await waitFor(() => expect(api.calls("POST /requests/r-1/reject")).toHaveLength(1))
    expect(api.calls("POST /requests/r-1/reject")[0].body).toEqual({
      rejection_reason: "No hay cupo este mes",
      notes: null,
    })
    // Rechazar no debe disparar la aprobación del formulario de fondo.
    expect(api.calls("POST /requests/r-1/approve")).toHaveLength(0)
  })

  it("avisa que el solicitante no puede autoaprobarse y deshabilita Aprobar", async () => {
    mockApi({
      "GET /requests/r-1": makeRequest({
        ...submitted,
        requested_by: { id: testUser.id, full_name: testUser.full_name },
        self_approval_allowed: false,
      }),
      "GET /availability": { items: [makeAvailability()] },
    })
    renderRoute("/aprobaciones/r-1")
    expect(await screen.findByText("No podés aprobar tu propia solicitud")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Aprobar" })).toBeDisabled()
  })

  it("con autoaprobación permitida el solicitante puede aprobar; muestra el 403 del backend", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /requests/r-1": makeRequest({
        ...submitted,
        requested_by: { id: testUser.id, full_name: testUser.full_name },
        self_approval_allowed: true,
      }),
      "GET /availability": { items: [makeAvailability()] },
      "POST /requests/r-1/approve": () => apiError(403, "self_approval_not_allowed"),
    })
    renderRoute("/aprobaciones/r-1")
    const approve = await screen.findByRole("button", { name: "Aprobar" })
    expect(approve).toBeEnabled()
    await user.click(approve)
    expect(
      await screen.findByText(/la política de aprobación no permite autoaprobarla/)
    ).toBeInTheDocument()
  })

  it("informa si el usuario ya decidió la versión vigente", async () => {
    mockApi({
      "GET /requests/r-1": makeRequest({
        ...submitted,
        required_approvals: 2,
        approvals: [makeApproval({ approver: { id: testUser.id, full_name: testUser.full_name } })],
      }),
      "GET /availability": { items: [makeAvailability()] },
    })
    renderRoute("/aprobaciones/r-1")
    expect(await screen.findByText("Ya registraste tu decisión")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Aprobar" })).toBeDisabled()
    expect(screen.getByRole("button", { name: "Rechazar" })).toBeDisabled()
  })

  it("los usuarios de cliente no acceden a las aprobaciones aunque tengan el permiso", async () => {
    mockApi()
    const { router } = renderRoute("/aprobaciones", {
      session: authResponse({
        user_type: "external",
        customer: { id: "c-1", business_name: "Distribuidora Norte S.A." },
        permissions: ["approvals.decide", "requests.read"],
      }),
    })
    await waitFor(() => expect(router.state.location.pathname).toBe("/403"))
  })

  it("políticas: crea una con alcance de cliente y tipo, y desactiva otra", async () => {
    const user = userEvent.setup()
    const global = makeApprovalPolicy()
    const api = mockApi({
      "GET /approval-policies": page([global]),
      "GET /customers": page([
        {
          id: "c-1",
          business_name: "Distribuidora Norte S.A.",
          is_active: true,
        },
      ]),
      "POST /approval-policies": () =>
        jsonResponse({ ...global, id: "pol-2", customer_id: "c-1" }, 201),
      "POST /approval-policies/pol-1/disable": () => jsonResponse({ ...global, is_active: false }),
    })
    renderRoute("/politicas-aprobacion")
    const table = within(await screen.findByRole("table", { name: "Políticas de aprobación" }))
    expect(await table.findByText("Todos los clientes")).toBeInTheDocument()
    expect(table.getByText("1 aprobación · sin autoaprobación")).toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Nueva política" }))
    const form = within(await screen.findByRole("form", { name: "Política de aprobación" }))
    const customer = form.getByLabelText("Cliente")
    await waitFor(() => expect(within(customer).getAllByRole("option")).toHaveLength(2))
    await user.selectOptions(customer, "c-1")
    await user.selectOptions(form.getByLabelText("Tipo de solicitud"), "DISPATCH")
    await user.selectOptions(form.getByLabelText("Aprobaciones requeridas"), "2")
    await user.click(form.getByRole("button", { name: "Crear política" }))
    await waitFor(() => expect(api.calls("POST /approval-policies")).toHaveLength(1))
    expect(api.calls("POST /approval-policies")[0].body).toEqual({
      customer_id: "c-1",
      request_type: "DISPATCH",
      requires_approval: true,
      required_approvals: 2,
      allow_self_approval: false,
    })

    await user.click(
      await screen.findByRole("button", { name: "Desactivar política de Todos los clientes" })
    )
    const confirm = within(await screen.findByRole("alertdialog"))
    await user.click(confirm.getByRole("button", { name: "Desactivar" }))
    await waitFor(() => expect(api.calls("POST /approval-policies/pol-1/disable")).toHaveLength(1))
  })

  it("políticas: filtra por cliente, tipo y estado (booleanos true/false) y muestra customer_name", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /approval-policies": page([
        makeApprovalPolicy({
          id: "pol-3",
          customer_id: "c-9",
          customer_name: "Cliente Sin Acceso S.R.L.",
          request_type: "PICKUP",
        }),
      ]),
      "GET /customers": page([]),
    })
    renderRoute("/politicas-aprobacion")
    const table = within(await screen.findByRole("table", { name: "Políticas de aprobación" }))
    // El nombre viene de la política, no de la lista de clientes.
    expect(await table.findByText("Cliente Sin Acceso S.R.L.")).toBeInTheDocument()
    expect(screen.getByText("1 política")).toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText("Filtrar por tipo"), "PICKUP")
    await user.click(screen.getByRole("button", { name: "Inactivos" }))
    await waitFor(() => {
      const query = new URLSearchParams(api.calls("GET /approval-policies").at(-1)!.search)
      expect(query.get("request_type")).toBe("PICKUP")
      expect(query.get("is_active")).toBe("false")
      expect(query.get("page")).toBe("1")
    })
    await user.click(screen.getByRole("button", { name: "Activos" }))
    await waitFor(() => {
      const query = new URLSearchParams(api.calls("GET /approval-policies").at(-1)!.search)
      expect(query.get("is_active")).toBe("true")
    })
  })

  it("políticas: al editar solo envía las reglas (sin cliente ni tipo)", async () => {
    const user = userEvent.setup()
    const policy = makeApprovalPolicy({
      id: "pol-3",
      customer_id: "c-9",
      customer_name: "Cliente Sin Acceso S.R.L.",
      request_type: "DISPATCH",
    })
    const api = mockApi({
      "GET /approval-policies": page([policy]),
      "GET /customers": page([]),
      "PATCH /approval-policies/pol-3": () =>
        jsonResponse({ ...policy, required_approvals: 3, allow_self_approval: true }),
    })
    renderRoute("/politicas-aprobacion")
    await user.click(
      await screen.findByRole("button", {
        name: "Editar política de Cliente Sin Acceso S.R.L.",
      })
    )
    const form = within(await screen.findByRole("form", { name: "Política de aprobación" }))
    const customer = form.getByLabelText("Cliente")
    expect(customer).toBeDisabled()
    expect(customer).toHaveDisplayValue("Cliente Sin Acceso S.R.L.")
    expect(form.getByLabelText("Tipo de solicitud")).toBeDisabled()
    await user.selectOptions(form.getByLabelText("Aprobaciones requeridas"), "3")
    await user.click(form.getByLabelText("Permitir autoaprobación"))
    await user.click(form.getByRole("button", { name: "Guardar cambios" }))
    await waitFor(() => expect(api.calls("PATCH /approval-policies/pol-3")).toHaveLength(1))
    expect(api.calls("PATCH /approval-policies/pol-3")[0].body).toEqual({
      requires_approval: true,
      required_approvals: 3,
      allow_self_approval: true,
    })
  })
})
